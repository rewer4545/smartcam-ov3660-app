"""Periodic OV3660 JPEGs for visual motion and camera-health checks on the PC."""
from collections import OrderedDict, deque
import hmac
import re
import secrets
import sqlite3
import threading
import time

import cv2
import numpy as np

from uploads import save_frame

GRID=(32,24)
MIN_SAMPLE=.35
MAX_GAP=4.0
ISSUE_SECONDS=8.0
MOTION_FRACTION=.05

def signature(jpeg):
    # Read SOF before decompression so memory use is bounded by accepted camera dimensions.
    pos=2
    if jpeg[:2]!=b"\xff\xd8" or jpeg[-2:]!=b"\xff\xd9":
        raise ValueError("invalid_jpeg")
    while pos+8<len(jpeg) and jpeg[pos]==255:
        while pos<len(jpeg) and jpeg[pos]==255:
            pos+=1
        if pos+7>=len(jpeg):
            break
        marker=jpeg[pos]
        size=int.from_bytes(jpeg[pos+1:pos+3],"big")
        if size<2 or pos+1+size>len(jpeg) or marker==218:
            break
        if marker in (192,193,194):
            h=int.from_bytes(jpeg[pos+4:pos+6],"big")
            w=int.from_bytes(jpeg[pos+6:pos+8],"big")
            if size<8 or not (32<=w<=1600 and 24<=h<=1200):
                break
            img=cv2.imdecode(np.frombuffer(jpeg,np.uint8),cv2.IMREAD_REDUCED_GRAYSCALE_8)
            if img is not None:
                return cv2.resize(img,GRID,interpolation=cv2.INTER_AREA)
            break
        pos+=1+size
    raise ValueError("invalid_scene_image")

def changed_fraction(frame,other):
    raw=frame.astype(np.int16)-other
    # Uniform exposure shifts are common when the camera switches its lamp on.
    return float(np.mean(np.abs(raw-np.median(raw))>=18))

def issue_for(frame,reference):
    if float(frame.std())<4 or float(np.percentile(frame,95))<16:
        return "scene_obscured"
    if reference is None:
        return ""
    a=frame.astype(np.float32)-frame.mean()
    b=reference.astype(np.float32)-reference.mean()
    similarity=float(np.sum(a*b)/max(1.,float(np.linalg.norm(a)*np.linalg.norm(b))))
    if similarity<.43 and changed_fraction(frame,reference)>.42:
        return "scene_shifted"
    return ""

class Samples:
    def __init__(self):
        self.boot=None
        self.seq=0
        self.recent_boots=deque(maxlen=8)
        self.at=None
        self.latest=None
        self.frame_id=None
        self.previous=None
        self.motion_origin=None
        self.history=deque(maxlen=2)
        self.capture=None
        self.cooldown=0
        self.candidate=None
        self.candidate_at=0
        self.count=0
        self.revision=None

    def clear_window(self):
        self.previous=self.motion_origin=self.capture=None
        self.history.clear()
        self.candidate=None
        self.count=0

    def burst(self,grid,jpeg,now,count):
        origin=self.motion_origin
        if self.capture is not None:
            self.capture.append(jpeg)
        elif self.previous is not None and now>=self.cooldown:
            if origin is not None and changed_fraction(grid,origin)>=MOTION_FRACTION:
                self.capture=[*self.history,jpeg]
                self.motion_origin=None
            else:
                delta=changed_fraction(grid,self.previous)
                self.motion_origin=self.previous if delta>=MOTION_FRACTION else None
        self.history.append(jpeg)
        self.previous=grid
        if self.capture is not None and len(self.capture)>=count:
            frames=self.capture[-count:]
            self.capture=self.motion_origin=None
            self.cooldown=now+12
            return frames
        return None

class SceneMonitor:
    def __init__(self,store,worker):
        self.store,self.worker=store,worker
        self.lock=threading.Lock()
        self.samples=OrderedDict()

    def preview(self,camera):
        current = self.preview_with_time(camera)
        return current[:2] if current else None

    def preview_with_time(self,camera):
        with self.lock:
            sample=self.samples.get(camera)
            if sample and sample.at is not None and time.monotonic()-sample.at<15:
                return sample.latest, sample.frame_id, time.time() - (time.monotonic() - sample.at)
        return None

    def reset(self,camera):
        with self.lock,self.store.db() as db:
            db.execute("DELETE FROM scene_settings WHERE camera=?",(camera,))
            if camera in self.samples:
                self.samples[camera].clear_window()

    def ingest(self,camera,boot,seq,jpeg,now=None):
        now=time.monotonic() if now is None else now
        grid=signature(jpeg)
        with self.lock:
            s=self.samples.get(camera)
            if s is None:
                if len(self.samples)>=8:
                    self.samples.popitem(last=False)
                s=self.samples[camera]=Samples()
            self.samples.move_to_end(camera)
            if boot!=s.boot:
                if boot in s.recent_boots:
                    return
                if s.boot is not None:
                    s.recent_boots.append(s.boot)
                s.boot,s.seq,s.at=boot,0,None
                s.clear_window()
            if seq<=s.seq:
                return
            s.seq=seq
            if s.at is not None and now-s.at<MIN_SAMPLE:
                return
            if s.at is not None and now-s.at>MAX_GAP:
                s.clear_window()
            s.latest,s.at,s.frame_id=jpeg,now,f"{boot}-{seq}"
            wall=time.time()
            with self.store.db() as db:
                db.execute("BEGIN IMMEDIATE")
                setting=self.store.setting(db,camera)
                if s.revision!=setting["revision"]:
                    s.clear_window()
                    s.revision=setting["revision"]
                if setting["mode"]=="disarmed":
                    return
                db.execute("INSERT OR IGNORE INTO scene_settings(camera) VALUES (?)",(camera,))
                row=db.execute("SELECT * FROM scene_settings WHERE camera=?",(camera,)).fetchone()
                ref=np.frombuffer(row["reference"],np.uint8).reshape(GRID[::-1]) if row["reference"] else None
                reason=issue_for(grid,ref)
                if reason!=s.candidate:
                    s.candidate,s.candidate_at,s.count=reason,now,0
                s.count+=1
                if ref is None and not reason and s.count>=3 and s.previous is not None:
                    if changed_fraction(grid,s.previous)<.035:
                        db.execute("UPDATE scene_settings SET reference=? WHERE camera=?",(grid.tobytes(),camera))
                settled=s.count>=3 and ((reason and now-s.candidate_at>=ISSUE_SECONDS) or
                                          (not reason and now-s.candidate_at>=2))
                if settled and row["issue"]!=reason:
                    db.execute("UPDATE scene_settings SET issue=?,changed=? WHERE camera=?",(reason,wall,camera))
                    if reason:
                        db.execute("INSERT INTO notices(camera,kind,at) VALUES (?,?,?)",(camera,reason,wall))
                pir=db.execute("SELECT 1 FROM events WHERE camera=? AND source='pir' AND first>=? LIMIT 1",
                               (camera,wall-10)).fetchone()
            if reason=="scene_obscured" or (reason=="scene_shifted" and row["issue"]==reason) or pir:
                s.capture=s.motion_origin=None
                s.previous=grid
                s.history.clear()
                return
            frames=s.burst(grid,jpeg,now,self.worker.analyzer.settings["expected_frames"])
            if frames:
                event="v"+secrets.token_hex(10)
                for i,data in enumerate(frames,1):
                    save_frame(self.store.output,self.store,self.worker,camera,event,i,"vision",data)

def handle_probe(h):
    from server import IDENTIFIER, WINDOWS_DEVICE, MAX_JPEG_BYTES
    if not hmac.compare_digest(h.headers.get("X-Camera-Token","").encode(),h.server.token):
        h.reply(401,error="invalid_token");return
    cam=h.headers.get("X-Camera-Id","")
    boot=h.headers.get("X-Probe-Boot","")
    number=h.headers.get("X-Probe-Seq","")
    if (not IDENTIFIER.fullmatch(cam) or WINDOWS_DEVICE.fullmatch(cam) or
            not re.fullmatch(r"[0-9a-f]{16}",boot) or not re.fullmatch(r"[1-9]\d{0,9}",number)):
        h.reply(400,error="invalid_probe_metadata");return
    if h.headers.get_content_type()!="image/jpeg":
        h.reply(415,error="expected_image_jpeg");return
    from stream_proxy import record_camera_ip
    record_camera_ip(h.server, cam, h.client_address[0])
    try:
        size=int(h.headers.get("Content-Length","0"))
        if not 4<size<=MAX_JPEG_BYTES:
            h.reply(413,error="invalid_image_size");return
        data=h.rfile.read(size)
        if len(data)!=size:
            raise ValueError("incomplete_image")
        h.server.scene.ingest(cam,boot,int(number),data)
    except TimeoutError:
        h.reply(408,error="read_timeout");return
    except (ValueError,cv2.error):
        h.reply(400,error="invalid_scene_image");return
    except (OSError,sqlite3.Error):
        h.reply(503,error="scene_unavailable");return
    h.reply(200,ok=True)
