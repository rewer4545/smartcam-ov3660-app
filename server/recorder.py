"""Single-pull MJPEG Stream Hub, continuous motion MP4 recorder, and stranger snapshot capture."""
from collections import deque
from datetime import datetime
import http.client
import os
from pathlib import Path
import queue
import re
import secrets
import shutil
import socket
import subprocess
import threading
import time
import unicodedata

import cv2
import numpy as np

from scene import MOTION_FRACTION, changed_fraction, signature

STREAM_PORT = 81
TARGET_FPS = 10
PRE_BUFFER_FRAMES = 60  # ~5-6 seconds at ~10 fps in RAM
POST_MOTION_SECONDS = float(os.getenv("RECORD_POST_SECONDS", "10"))
MAX_CLIP_SECONDS = float(os.getenv("RECORD_MAX_CLIP_SECONDS", "300"))
RECORDING_MAX_GB = float(os.getenv("RECORDING_MAX_GB", "5.0"))
MOTION_CHECK_INTERVAL = 0.45
SCENE_FEED_INTERVAL = 1.0
OVERLAY_INTERVAL_S = 0.45
OVERLAY_TTL_S = 1.8
MAX_JPEG_BYTES = 1024 * 1024
RECORDING_ID_RE = re.compile(r"^[A-Za-z0-9_-]{4,64}$")
MEDIA_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]{4,96}\.(?:mp4|avi|jpg)$")

REASON_LABELS = {
    "unknown_person": "Người lạ đã xác nhận",
    "restricted_zone": "Người trong vùng cấm",
    "unverified_person": "Người chưa xác minh",
}
REASON_ASCII = {
    "unknown_person": "NGUOI LA",
    "restricted_zone": "VUNG CAM",
    "unverified_person": "CHUA XAC MINH",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS recordings(
    id TEXT PRIMARY KEY,
    camera TEXT NOT NULL,
    filename TEXT NOT NULL,
    started_at REAL NOT NULL,
    ended_at REAL NOT NULL DEFAULT 0,
    duration_s REAL NOT NULL DEFAULT 0,
    size_bytes INTEGER NOT NULL DEFAULT 0,
    trigger TEXT NOT NULL DEFAULT 'motion',
    stranger INTEGER NOT NULL DEFAULT 0,
    stranger_photo TEXT NOT NULL DEFAULT '',
    stranger_event TEXT NOT NULL DEFAULT '',
    stranger_reason TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'recording'
);
CREATE INDEX IF NOT EXISTS recordings_cam_time ON recordings(camera, started_at DESC);
CREATE TABLE IF NOT EXISTS stranger_photos(
    id TEXT PRIMARY KEY,
    camera TEXT NOT NULL,
    filename TEXT NOT NULL,
    created_at REAL NOT NULL,
    event_id TEXT NOT NULL DEFAULT '',
    recording_id TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL DEFAULT 'unknown_person',
    label TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS stranger_photos_cam_time ON stranger_photos(camera, created_at DESC);
CREATE TABLE IF NOT EXISTS record_settings(
    camera TEXT PRIMARY KEY,
    auto_record INTEGER NOT NULL DEFAULT 1
);
"""


def iter_mjpeg_frames(stream, stop_event):
    """Yield complete JPEG frames from a multipart/x-mixed-replace HTTP response."""
    buf = bytearray()
    while not stop_event.is_set():
        chunk = stream.read(8192)
        if not chunk:
            break
        buf.extend(chunk)
        while True:
            soi = buf.find(b"\xff\xd8\xff")
            if soi < 0:
                if len(buf) > 4096:
                    del buf[:-4]
                break
            if soi > 0:
                del buf[:soi]
            eoi = buf.find(b"\xff\xd9", 3)
            if eoi < 0:
                if len(buf) > MAX_JPEG_BYTES:
                    buf.clear()
                break
            end = eoi + 2
            frame = bytes(buf[:end])
            del buf[:end]
            if 4 < len(frame) <= MAX_JPEG_BYTES:
                yield frame


def annotate_stranger_jpeg(jpeg_bytes, frame_info, reason, camera, ts=None):
    """Draw crisp bounding boxes and a readable timestamp banner onto a stranger snapshot."""
    arr = np.frombuffer(jpeg_bytes, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        return jpeg_bytes
    h, w = img.shape[:2]
    detections = (frame_info or {}).get("detections") or []
    for det in detections:
        if det.get("label") != "person":
            continue
        box = det.get("box_xyxy")
        if box and len(box) == 4:
            x1, y1, x2, y2 = [int(round(v)) for v in box]
            x1, y1 = max(0, x1), max(0, y1)
            x2, y2 = min(w - 1, x2), min(h - 1, y2)
            cv2.rectangle(img, (x1, y1), (x2, y2), (38, 38, 235), 2)
        face = det.get("face") or {}
        fbox = face.get("face_box")
        if fbox and len(fbox) == 4:
            fx1, fy1, fx2, fy2 = [int(round(v)) for v in fbox]
            fx1, fy1 = max(0, fx1), max(0, fy1)
            fx2, fy2 = min(w - 1, fx2), min(h - 1, fy2)
            cv2.rectangle(img, (fx1, fy1), (fx2, fy2), (0, 220, 255), 2)

    tag = REASON_ASCII.get(reason, "CANH BAO")
    stamp = datetime.fromtimestamp(ts or time.time()).strftime("%Y-%m-%d %H:%M:%S")
    banner = f"{tag} | {stamp} | {camera}"
    font = cv2.FONT_HERSHEY_SIMPLEX
    scale = max(0.45, min(0.7, w / 1200.0))
    thickness = 1 if scale < 0.55 else 2
    (tw, th), _ = cv2.getTextSize(banner, font, scale, thickness)
    pad_x, pad_y = 10, 8
    overlay = img.copy()
    cv2.rectangle(overlay, (0, 0), (min(w, tw + pad_x * 2), th + pad_y * 2), (18, 22, 32), -1)
    cv2.addWeighted(overlay, 0.72, img, 0.28, 0, img)
    cv2.putText(img, banner, (pad_x, pad_y + th), font, scale, (255, 255, 255), thickness, cv2.LINE_AA)
    ok, encoded = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
    return encoded.tobytes() if ok else jpeg_bytes


def _ascii_label(text):
    """Transliterate Vietnamese/Unicode names into clean ASCII for OpenCV Hershey fonts."""
    if not text:
        return ""
    s = str(text).replace("đ", "d").replace("Đ", "D")
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")
    return " ".join(s.split())[:28]


def _draw_corners(img, x1, y1, x2, y2, color, thickness=3):
    corner = max(8, min(22, (x2 - x1) // 4, (y2 - y1) // 4))
    cv2.line(img, (x1, y1), (x1 + corner, y1), color, thickness, cv2.LINE_AA)
    cv2.line(img, (x1, y1), (x1, y1 + corner), color, thickness, cv2.LINE_AA)
    cv2.line(img, (x2, y1), (x2 - corner, y1), color, thickness, cv2.LINE_AA)
    cv2.line(img, (x2, y1), (x2, y1 + corner), color, thickness, cv2.LINE_AA)
    cv2.line(img, (x1, y2), (x1 + corner, y2), color, thickness, cv2.LINE_AA)
    cv2.line(img, (x1, y2), (x1, y2 - corner), color, thickness, cv2.LINE_AA)
    cv2.line(img, (x2, y2), (x2 - corner, y2), color, thickness, cv2.LINE_AA)
    cv2.line(img, (x2, y2), (x2, y2 - corner), color, thickness, cv2.LINE_AA)


def render_live_overlay(jpeg_bytes, items, src_size=(0, 0), zone=None):
    """Draw sleek color-coded person/face/pet/zone bounding boxes onto a live stream JPEG."""
    if not items and not zone:
        return jpeg_bytes
    img = cv2.imdecode(np.frombuffer(jpeg_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        return jpeg_bytes
    h, w = img.shape[:2]
    sw, sh = src_size if (src_size and src_size[0] > 0 and src_size[1] > 0) else (w, h)
    sx, sy = w / float(sw), h / float(sh)
    font = cv2.FONT_HERSHEY_SIMPLEX
    scale = max(0.45, min(0.62, w / 1300.0))

    if zone and len(zone) == 4:
        zx1, zy1 = max(0, int(round(zone[0] * w))), max(0, int(round(zone[1] * h)))
        zx2, zy2 = min(w - 1, int(round(zone[2] * w))), min(h - 1, int(round(zone[3] * h)))
        if zx2 > zx1 and zy2 > zy1:
            zcol = (0, 215, 255)
            cv2.rectangle(img, (zx1, zy1), (zx2, zy2), zcol, 1, cv2.LINE_AA)
            _draw_corners(img, zx1, zy1, zx2, zy2, zcol, 2)
            cv2.putText(img, "VUNG CAM", (zx1 + 6, max(16, zy1 + 16)), font, 0.42, zcol, 1, cv2.LINE_AA)

    # Color map (BGR): emerald for known, red for stranger/zone, amber for person, sky-blue for pet
    palette = {
        "known": (129, 185, 16),
        "stranger": (68, 68, 239),
        "person": (11, 158, 245),
        "pet": (248, 189, 56),
    }
    for item in items or ():
        box = item.get("box")
        if not box or len(box) != 4:
            continue
        x1 = max(0, min(w - 1, int(round(box[0] * sx))))
        y1 = max(0, min(h - 1, int(round(box[1] * sy))))
        x2 = max(0, min(w - 1, int(round(box[2] * sx))))
        y2 = max(0, min(h - 1, int(round(box[3] * sy))))
        if x2 <= x1 or y2 <= y1:
            continue
        kind = item.get("kind", "person")
        color = palette.get(kind, palette["person"])
        cv2.rectangle(img, (x1, y1), (x2, y2), color, 2, cv2.LINE_AA)
        _draw_corners(img, x1, y1, x2, y2, color, 3)

        fbox = item.get("face_box")
        if fbox and len(fbox) == 4:
            fx1 = max(0, min(w - 1, int(round(fbox[0] * sx))))
            fy1 = max(0, min(h - 1, int(round(fbox[1] * sy))))
            fx2 = max(0, min(w - 1, int(round(fbox[2] * sx))))
            fy2 = max(0, min(h - 1, int(round(fbox[3] * sy))))
            if fx2 > fx1 and fy2 > fy1:
                cv2.rectangle(img, (fx1, fy1), (fx2, fy2), (0, 230, 255), 1, cv2.LINE_AA)

        text = item.get("text") or "NGUOI"
        (tw, th), _ = cv2.getTextSize(text, font, scale, 1)
        pad_x, pad_y = 6, 4
        pill_h = th + pad_y * 2
        py1 = max(0, y1 - pill_h)
        py2 = py1 + pill_h
        px2 = min(w - 1, x1 + tw + pad_x * 2)
        cv2.rectangle(img, (x1, py1), (px2, py2), color, -1)
        cv2.putText(img, text, (x1 + pad_x, py2 - pad_y), font, scale, (255, 255, 255), 1, cv2.LINE_AA)

    ok, encoded = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 82])
    return encoded.tobytes() if ok else jpeg_bytes


def build_overlay_items(pred, raw_jpeg, watch=None, zone=None, gallery=None):
    """Convert YOLOX detections (+ optional non-blocking face matching) into live overlay box specs."""
    if not pred:
        return [], (0, 0)
    w, h = int(pred.get("width") or 0), int(pred.get("height") or 0)
    dets = pred.get("detections") or []
    if not dets or w <= 0 or h <= 0:
        return [], (w, h)

    persons = [d for d in dets if d.get("label") == "person" and d.get("box_xyxy")]
    votes = [({"vote": "uncertain"}, None)] * len(persons)
    if persons and watch is not None and getattr(watch, "faces", None) is not None:
        faces_engine = watch.faces
        try:
            img = cv2.imdecode(np.frombuffer(raw_jpeg, dtype=np.uint8), cv2.IMREAD_COLOR)
            found = faces_engine.try_observe(img) if hasattr(faces_engine, "try_observe") else faces_engine.observe(img)
            if found:
                from watch import face_votes
                votes = face_votes(found, [p["box_xyxy"] for p in persons], gallery or {})
        except Exception:
            pass

    items = []
    for det, (obs, _) in zip(persons, votes):
        box = det["box_xyxy"]
        conf_pct = int(round(float(det.get("confidence") or 0) * 100))
        in_zone = False
        if zone and len(zone) == 4:
            cx = ((box[0] + box[2]) / 2.0) / w
            by = box[3] / float(h)
            in_zone = (zone[0] <= cx <= zone[2] and zone[1] <= by <= zone[3])
        vote = obs.get("vote")
        if in_zone:
            kind, text = "stranger", f"VUNG CAM {conf_pct}%"
        elif vote == "known" and obs.get("name"):
            kind, text = "known", "QUEN: " + _ascii_label(obs["name"])
        elif vote == "unknown":
            kind, text = "stranger", f"NGUOI LA {conf_pct}%"
        else:
            kind, text = "person", f"NGUOI {conf_pct}%"
        items.append({"kind": kind, "box": box, "face_box": obs.get("face_box"), "text": text})

    for det in dets:
        lbl = det.get("label")
        if lbl in ("dog", "cat") and det.get("box_xyxy"):
            conf_pct = int(round(float(det.get("confidence") or 0) * 100))
            name_vi = "CHO" if lbl == "dog" else "MEO"
            items.append({"kind": "pet", "box": det["box_xyxy"], "text": f"{name_vi} {conf_pct}%"})
    return items, (w, h)


def render_event_photo(event_dir, filename):
    """Render an event JPEG with person/face/pet/zone bounding boxes from its analysis.json."""
    import json

    photo_path = Path(event_dir) / filename
    raw = photo_path.read_bytes()
    report_path = Path(event_dir) / "analysis.json"
    if not report_path.is_file():
        return raw
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return raw
    frame = next((f for f in (report.get("frames") or ()) if f.get("file") == filename and f.get("status") == "ok"), None)
    if not frame:
        return raw
    tracks = {t["id"]: t for t in ((report.get("watch") or {}).get("tracks") or ()) if "id" in t}
    zone = (report.get("watch") or {}).get("zone")
    items = []
    for det in frame.get("detections") or ():
        box = det.get("box_xyxy")
        if not box or len(box) != 4:
            continue
        lbl = det.get("label")
        conf_pct = int(round(float(det.get("confidence") or 0) * 100))
        if lbl == "person":
            tr = tracks.get(det.get("track"), {})
            face = det.get("face") or {}
            if det.get("in_zone") or tr.get("zone_confirmed"):
                kind, text = "stranger", f"VUNG CAM {conf_pct}%"
            elif tr.get("identity") == "known" and tr.get("name"):
                kind, text = "known", "QUEN: " + _ascii_label(tr["name"])
            elif face.get("vote") == "known" and face.get("name"):
                kind, text = "known", "QUEN: " + _ascii_label(face["name"])
            elif tr.get("identity") == "unknown" or face.get("vote") == "unknown":
                kind, text = "stranger", f"NGUOI LA {conf_pct}%"
            else:
                kind, text = "person", f"NGUOI {conf_pct}%"
            items.append({"kind": kind, "box": box, "face_box": face.get("face_box"), "text": text})
        elif lbl in ("dog", "cat"):
            name_vi = "CHO" if lbl == "dog" else "MEO"
            items.append({"kind": "pet", "box": box, "text": f"{name_vi} {conf_pct}%"})
    if not items and not zone:
        return raw
    return render_live_overlay(raw, items, src_size=(frame.get("width", 0), frame.get("height", 0)), zone=zone)


class ClipWriter:
    """Asynchronous JPEG-to-MP4 (ffmpeg H.264) writer with OpenCV MJPG AVI fallback."""

    def __init__(self, target_dir, clip_id, fps=TARGET_FPS, ffmpeg_path=None):
        self.clip_id = clip_id
        self.fps = max(1, int(fps))
        self.ffmpeg_path = ffmpeg_path if ffmpeg_path is not None else shutil.which("ffmpeg")
        self.ext = ".mp4" if self.ffmpeg_path else ".avi"
        self.filename = f"{clip_id}{self.ext}"
        self.path = target_dir / self.filename
        self.queue = queue.Queue(maxsize=120)
        self.frames_written = 0
        self.failed = False
        self._closed = False
        self._proc = None
        self._cv_writer = None
        self._thread = threading.Thread(target=self._run, name=f"rec-{clip_id[-6:]}", daemon=True)
        self._thread.start()

    def push(self, jpeg_bytes):
        if self._closed or self.failed:
            return False
        try:
            self.queue.put_nowait(jpeg_bytes)
            return True
        except queue.Full:
            return False

    def _open_ffmpeg(self):
        cmd = [
            self.ffmpeg_path,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "mjpeg",
            "-framerate",
            str(self.fps),
            "-i",
            "pipe:0",
            "-vf",
            "scale=trunc(iw/2)*2:trunc(ih/2)*2",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-crf",
            "24",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(self.path),
        ]
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self._proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creationflags,
        )

    def _write_cv(self, jpeg_bytes):
        img = cv2.imdecode(np.frombuffer(jpeg_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            return
        if self._cv_writer is None:
            h, w = img.shape[:2]
            fourcc = cv2.VideoWriter_fourcc(*"MJPG")
            self._cv_writer = cv2.VideoWriter(str(self.path), fourcc, float(self.fps), (w, h))
            if not self._cv_writer.isOpened():
                self.failed = True
                return
        self._cv_writer.write(img)
        self.frames_written += 1

    def _run(self):
        try:
            if self.ffmpeg_path:
                self._open_ffmpeg()
            while True:
                item = self.queue.get()
                if item is None:
                    break
                if self.failed:
                    continue
                if self._proc is not None:
                    try:
                        self._proc.stdin.write(item)
                        self.frames_written += 1
                    except (BrokenPipeError, OSError):
                        self.failed = True
                else:
                    self._write_cv(item)
        except OSError:
            self.failed = True
        finally:
            if self._proc is not None:
                try:
                    if self._proc.stdin:
                        self._proc.stdin.close()
                except OSError:
                    pass
                try:
                    rc = self._proc.wait(timeout=20)
                    if rc != 0:
                        self.failed = True
                except subprocess.TimeoutExpired:
                    self._proc.kill()
                    self._proc.wait()
                    self.failed = True
            if self._cv_writer is not None:
                self._cv_writer.release()

    def finish(self):
        if not self._closed:
            self._closed = True
            try:
                self.queue.put(None, timeout=2.0)
            except queue.Full:
                while not self.queue.empty():
                    try:
                        self.queue.get_nowait()
                    except queue.Empty:
                        break
                self.queue.put(None)
        self._thread.join(timeout=25)
        ok = (not self.failed) and self.frames_written > 0 and self.path.is_file() and self.path.stat().st_size > 0
        size = self.path.stat().st_size if self.path.is_file() else 0
        if not ok and self.path.is_file():
            try:
                self.path.unlink()
            except OSError:
                pass
            size = 0
        return ok, size


class CameraHub:
    """Single upstream MJPEG connection per camera fanning out to viewers, motion detector, and recorder."""

    def __init__(self, manager, camera):
        self.manager = manager
        self.camera = camera
        self.lock = threading.Lock()
        self.frame_cond = threading.Condition(self.lock)
        self.latest_raw_jpeg = None
        self.latest_jpeg = None
        self.latest_seq = 0
        self.latest_mono = 0.0
        self.latest_wall = 0.0
        self.streaming = False
        self.subscribers = 0
        self.ip = None
        self.pre_buffer = deque(maxlen=PRE_BUFFER_FRAMES)

        # Live AI bounding-box overlay cache (non-blocking background thread)
        self._overlay_items = []
        self._overlay_src_size = (0, 0)
        self._overlay_zone = None
        self._overlay_at = 0.0
        self._overlay_last_seq = 0
        self._overlay_wake = threading.Event()
        self._overlay_thread = None
        self._zone_cache_at = 0.0
        self._zone_cache = None

        # Motion & scene bridge state
        self._prev_grid = None
        self._motion_origin = None
        self._last_motion_check = 0.0
        self._last_scene_feed = 0.0
        self._hub_boot = secrets.token_hex(8)
        self._scene_seq = 0

        # Active recording state
        self.auto_record = manager._load_auto_record(camera)
        self.manual_recording = False
        self.writer = None
        self.active_id = None
        self.active_started_mono = 0.0
        self.active_started_wall = 0.0
        self.record_until = 0.0
        self.last_finished_id = None
        self.last_finished_at = 0.0

        self._stop = threading.Event()
        self._thread = None

    def set_ip(self, ip):
        with self.lock:
            changed = self.ip != ip
            self.ip = ip
            should_start = self.manager.auto_pull and (self._thread is None or not self._thread.is_alive())
            if should_start and not self._stop.is_set():
                self._thread = threading.Thread(target=self._pull_loop, name=f"hub-{self.camera}", daemon=True)
                self._thread.start()
        return changed

    def stop(self):
        self._stop.set()
        self._overlay_wake.set()
        with self.frame_cond:
            self.frame_cond.notify_all()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=5)
        if self._overlay_thread and self._overlay_thread.is_alive():
            self._overlay_thread.join(timeout=3)
        self._finalize_active(time.time())

    def subscribe_enter(self):
        with self.lock:
            self.subscribers += 1
            self._ensure_overlay_thread_locked()
        self._overlay_wake.set()

    def subscribe_exit(self):
        with self.lock:
            if self.subscribers > 0:
                self.subscribers -= 1

    def _ensure_overlay_thread_locked(self):
        if (
            self.manager.detector is not None
            and not self._stop.is_set()
            and (self._overlay_thread is None or not self._overlay_thread.is_alive())
        ):
            self._overlay_thread = threading.Thread(
                target=self._overlay_loop, name=f"ovl-{self.camera}", daemon=True
            )
            self._overlay_thread.start()

    def _refresh_zone(self, now_m):
        if now_m - self._zone_cache_at >= 3.0:
            try:
                self._zone_cache = self.manager.store.zone(self.camera)
            except Exception:
                pass
            self._zone_cache_at = now_m
        return self._zone_cache

    def _overlay_loop(self):
        last_run = 0.0
        while not self._stop.is_set():
            self._overlay_wake.wait(timeout=OVERLAY_INTERVAL_S)
            self._overlay_wake.clear()
            if self._stop.is_set():
                break
            now_m = time.monotonic()
            if now_m - last_run < OVERLAY_INTERVAL_S:
                continue
            with self.lock:
                active = (self.subscribers > 0) or (self.writer is not None)
                raw = self.latest_raw_jpeg
                seq = self.latest_seq
                already = (seq == self._overlay_last_seq)
            if not active or raw is None or already:
                continue
            last_run = now_m
            self.run_overlay_once(raw, seq, now_mono=now_m)

    def run_overlay_once(self, raw_jpeg, seq=None, now_mono=None):
        """Run one non-blocking person/face detection pass to update live bounding boxes."""
        detector = self.manager.detector
        if detector is None or not raw_jpeg:
            return []
        pred = detector.try_detect(raw_jpeg) if hasattr(detector, "try_detect") else detector.detect(raw_jpeg)
        if pred is None:
            return None
        now_m = time.monotonic() if now_mono is None else now_mono
        zone = self._refresh_zone(now_m)
        gallery = self.manager.cached_gallery()
        items, src_size = build_overlay_items(pred, raw_jpeg, watch=self.manager.watch, zone=zone, gallery=gallery)
        with self.lock:
            self._overlay_items = items
            self._overlay_src_size = src_size
            self._overlay_zone = zone
            self._overlay_at = now_m
            if seq is not None:
                self._overlay_last_seq = seq
        return items

    def _apply_overlay(self, raw_jpeg, now_m):
        with self.lock:
            fresh = (now_m - self._overlay_at) <= OVERLAY_TTL_S
            items = list(self._overlay_items) if fresh else []
            src_size = self._overlay_src_size if fresh else (0, 0)
            zone = self._overlay_zone if fresh else self._zone_cache
        if not items and not zone:
            return raw_jpeg
        return render_live_overlay(raw_jpeg, items, src_size=src_size, zone=zone)

    def latest_preview(self, raw=False):
        with self.lock:
            jpg = self.latest_raw_jpeg if raw else self.latest_jpeg
            if jpg and (time.monotonic() - self.latest_mono) < 15.0:
                return jpg, f"hub-{self.latest_seq}", self.latest_wall
        return None

    def next_frame(self, after_seq, timeout=10.0):
        deadline = time.monotonic() + timeout
        with self.frame_cond:
            while not self._stop.is_set():
                if self.latest_seq > after_seq and self.latest_jpeg is not None:
                    return self.latest_seq, self.latest_jpeg
                rem = deadline - time.monotonic()
                if rem <= 0:
                    return None, None
                self.frame_cond.wait(timeout=min(rem, 0.5))
        return None, None

    def _pull_loop(self):
        token = self.manager.token_text
        while not self._stop.is_set():
            with self.lock:
                cam_ip = self.ip
            if not cam_ip:
                self._stop.wait(1.0)
                continue
            conn = None
            try:
                conn = http.client.HTTPConnection(cam_ip, STREAM_PORT, timeout=10)
                conn.request("GET", "/stream", headers={"X-Camera-Token": token})
                resp = conn.getresponse()
                ctype = resp.getheader("Content-Type", "")
                if resp.status != 200 or not ctype.lower().startswith("multipart/x-mixed-replace"):
                    resp.read()
                    raise OSError(f"unexpected stream status {resp.status}")
                with self.lock:
                    self.streaming = True
                for jpeg in iter_mjpeg_frames(resp, self._stop):
                    self.ingest_frame(jpeg)
            except OSError:
                pass
            finally:
                if conn is not None:
                    try:
                        conn.close()
                    except OSError:
                        pass
                with self.lock:
                    self.streaming = False
                self.check_idle_timeout()
            self._stop.wait(2.0)

    def _start_clip_locked(self, now_mono, now_wall, trigger):
        cam_dir = self.manager.root / self.camera
        cam_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.fromtimestamp(now_wall).strftime("%Y%m%d_%H%M%S")
        clip_id = f"rec_{stamp}_{secrets.token_hex(3)}"
        writer = ClipWriter(cam_dir, clip_id, fps=TARGET_FPS, ffmpeg_path=self.manager.ffmpeg_path)
        self.writer = writer
        self.active_id = clip_id
        self.active_started_mono = now_mono
        self.active_started_wall = now_wall
        self.record_until = now_mono + self.manager.post_motion_seconds
        pre_frames = [jpg for ts, jpg in self.pre_buffer if now_mono - ts <= 6.0]
        for jpg in pre_frames:
            writer.push(jpg)
        return clip_id, writer.filename

    def _record_row_started(self, clip_id, filename, started_wall, trigger):
        with self.manager.store.db() as db:
            db.execute(
                """INSERT OR REPLACE INTO recordings(id,camera,filename,started_at,trigger,status)
                   VALUES (?,?,?,?,?,'recording')""",
                (clip_id, self.camera, filename, started_wall, trigger),
            )

    def _finalize_active(self, ended_wall=None):
        with self.lock:
            writer = self.writer
            clip_id = self.active_id
            started_wall = self.active_started_wall
            self.writer = None
            self.active_id = None
            self.active_started_mono = 0.0
            self.active_started_wall = 0.0
            self.record_until = 0.0
        if writer is None or not clip_id:
            return None
        ended = ended_wall if ended_wall is not None else time.time()
        ok, size = writer.finish()
        duration = max(0.0, round(ended - started_wall, 1))
        status = "ready" if ok else "failed"
        with self.manager.store.db() as db:
            if ok:
                db.execute(
                    """UPDATE recordings SET ended_at=?,duration_s=?,size_bytes=?,status='ready'
                       WHERE id=?""",
                    (ended, duration, size, clip_id),
                )
            else:
                db.execute("DELETE FROM recordings WHERE id=?", (clip_id,))
        if ok:
            with self.lock:
                self.last_finished_id = clip_id
                self.last_finished_at = ended
            self.manager.enforce_storage_cap()
        return clip_id if ok else None

    def check_idle_timeout(self, now_mono=None, now_wall=None):
        now_m = time.monotonic() if now_mono is None else now_mono
        now_w = time.time() if now_wall is None else now_wall
        should_finish = False
        with self.lock:
            if self.writer is not None and not self.manual_recording and now_m >= self.record_until:
                should_finish = True
        if should_finish:
            self._finalize_active(now_w)

    def trigger_motion(self, trigger="motion", now_mono=None, now_wall=None):
        now_m = time.monotonic() if now_mono is None else now_mono
        now_w = time.time() if now_wall is None else now_wall
        started = None
        upgrade_id = None
        with self.lock:
            if not self.auto_record and trigger != "manual":
                return None
            if self.writer is None:
                started = self._start_clip_locked(now_m, now_w, trigger)
                clip_id = started[0]
            else:
                self.record_until = max(self.record_until, now_m + self.manager.post_motion_seconds)
                clip_id = self.active_id
                if trigger in ("pir", "stranger"):
                    upgrade_id = clip_id
        if started is not None:
            self._record_row_started(started[0], started[1], now_w, trigger)
        elif upgrade_id is not None:
            with self.manager.store.db() as db:
                db.execute(
                    "UPDATE recordings SET trigger=? WHERE id=? AND trigger='motion'",
                    (trigger, upgrade_id),
                )
        return clip_id

    def start_manual(self):
        now_m = time.monotonic()
        now_w = time.time()
        started = None
        with self.lock:
            self.manual_recording = True
            if self.writer is None:
                started = self._start_clip_locked(now_m, now_w, "manual")
                clip_id = started[0]
            else:
                clip_id = self.active_id
        if started is not None:
            self._record_row_started(started[0], started[1], now_w, "manual")
        return clip_id

    def stop_manual(self):
        with self.lock:
            self.manual_recording = False
        return self._finalize_active(time.time())

    def set_auto_record(self, enabled):
        enabled = bool(enabled)
        with self.lock:
            self.auto_record = enabled
        with self.manager.store.db() as db:
            db.execute(
                """INSERT INTO record_settings(camera,auto_record) VALUES (?,?)
                   ON CONFLICT(camera) DO UPDATE SET auto_record=excluded.auto_record""",
                (self.camera, int(enabled)),
            )
        if not enabled:
            with self.lock:
                should_stop = self.writer is not None and not self.manual_recording
            if should_stop:
                self._finalize_active(time.time())

    def ingest_frame(self, jpeg_bytes, now_mono=None, now_wall=None):
        now_m = time.monotonic() if now_mono is None else now_mono
        now_w = time.time() if now_wall is None else now_wall
        need_motion_check = False
        need_scene_feed = False
        writer = None
        should_finish = False
        should_rollover = False

        display_jpeg = self._apply_overlay(jpeg_bytes, now_m)
        wake_overlay = False
        with self.frame_cond:
            self.latest_raw_jpeg = jpeg_bytes
            self.latest_jpeg = display_jpeg
            self.latest_seq += 1
            self.latest_mono = now_m
            self.latest_wall = now_w
            self.pre_buffer.append((now_m, display_jpeg))
            self.frame_cond.notify_all()

            if now_m - self._last_motion_check >= MOTION_CHECK_INTERVAL:
                self._last_motion_check = now_m
                need_motion_check = True
            if self.manager.scene is not None and (now_m - self._last_scene_feed >= SCENE_FEED_INTERVAL):
                self._last_scene_feed = now_m
                self._scene_seq += 1
                scene_seq = self._scene_seq
                need_scene_feed = True
            else:
                scene_seq = 0
            writer = self.writer
            if writer is not None:
                writer.push(display_jpeg)
                if not self.manual_recording and now_m >= self.record_until:
                    should_finish = True
                elif now_m - self.active_started_mono >= self.manager.max_clip_seconds:
                    should_rollover = True
            if self.subscribers > 0 or writer is not None:
                self._ensure_overlay_thread_locked()
                wake_overlay = True
        if wake_overlay:
            self._overlay_wake.set()

        if need_motion_check:
            try:
                grid = signature(jpeg_bytes)
                motion = False
                with self.lock:
                    if self._prev_grid is not None:
                        if self.writer is not None:
                            motion = changed_fraction(grid, self._prev_grid) >= MOTION_FRACTION
                            self._motion_origin = None
                        elif self._motion_origin is not None and changed_fraction(grid, self._motion_origin) >= MOTION_FRACTION:
                            motion = True
                            self._motion_origin = None
                        else:
                            delta = changed_fraction(grid, self._prev_grid)
                            self._motion_origin = self._prev_grid if delta >= MOTION_FRACTION else None
                    self._prev_grid = grid
                if motion:
                    self.trigger_motion("motion", now_mono=now_m, now_wall=now_w)
                    should_finish = False
            except (ValueError, cv2.error):
                pass

        if need_scene_feed and self.manager.scene is not None:
            try:
                self.manager.scene.ingest(self.camera, self._hub_boot, scene_seq, jpeg_bytes, now=now_m)
            except Exception:
                pass

        if should_rollover:
            was_manual = False
            with self.lock:
                was_manual = self.manual_recording
            self._finalize_active(now_w)
            if was_manual:
                self.start_manual()
            else:
                self.trigger_motion("motion", now_mono=now_m, now_wall=now_w)
        elif should_finish:
            self._finalize_active(now_w)

    def status(self):
        now_m = time.monotonic()
        with self.lock:
            recording = self.writer is not None
            return {
                "streaming": self.streaming or (self.latest_jpeg is not None and (now_m - self.latest_mono) < 5.0),
                "recording": recording,
                "auto_record": self.auto_record,
                "manual_recording": self.manual_recording,
                "active_id": self.active_id,
                "active_started_at": self.active_started_wall if recording else 0,
                "active_duration_s": round(max(0.0, now_m - self.active_started_mono), 1) if recording else 0.0,
            }


class RecordingManager:
    """Coordinates per-camera Stream Hubs, continuous motion MP4 clips, and stranger snapshots."""

    def __init__(
        self,
        store,
        root,
        token=b"",
        scene=None,
        detector=None,
        watch=None,
        auto_pull=True,
        ffmpeg_path=None,
        post_motion_seconds=None,
        max_clip_seconds=None,
        max_gb=None,
    ):
        self.store = store
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.token_text = token.decode("ascii", "ignore") if isinstance(token, (bytes, bytearray)) else str(token)
        self.scene = scene
        self.detector = detector
        self.watch = watch
        self.auto_pull = auto_pull
        self.ffmpeg_path = ffmpeg_path if ffmpeg_path is not None else shutil.which("ffmpeg")
        self.post_motion_seconds = POST_MOTION_SECONDS if post_motion_seconds is None else float(post_motion_seconds)
        self.max_clip_seconds = MAX_CLIP_SECONDS if max_clip_seconds is None else float(max_clip_seconds)
        self.max_bytes = int((RECORDING_MAX_GB if max_gb is None else float(max_gb)) * (1024 ** 3))
        self.lock = threading.Lock()
        self.hubs = {}
        self._gallery_mtime = None
        self._gallery_cache = {}
        self._init_db()

    def cached_gallery(self):
        """Read nguoi_quen.json only when modified on disk."""
        if self.watch is None:
            return {}
        try:
            from faces import GALLERY_FILE, read_gallery
            gpath = self.store.path.parent / GALLERY_FILE
            mtime = gpath.stat().st_mtime if gpath.is_file() else None
            if mtime != self._gallery_mtime:
                self._gallery_cache, _ = read_gallery(self.store.path.parent)
                self._gallery_mtime = mtime
            return self._gallery_cache
        except Exception:
            return {}

    def _init_db(self):
        with self.store.db() as db:
            db.executescript(SCHEMA)
            stale = db.execute("SELECT id,camera,filename,started_at FROM recordings WHERE status='recording'").fetchall()
            for row in stale:
                fpath = self.root / row["camera"] / row["filename"]
                if fpath.is_file() and fpath.stat().st_size > 0:
                    mtime = fpath.stat().st_mtime
                    dur = max(0.0, round(mtime - row["started_at"], 1))
                    db.execute(
                        "UPDATE recordings SET ended_at=?,duration_s=?,size_bytes=?,status='ready' WHERE id=?",
                        (mtime, dur, fpath.stat().st_size, row["id"]),
                    )
                else:
                    db.execute("DELETE FROM recordings WHERE id=?", (row["id"],))

    def _load_auto_record(self, camera):
        with self.store.db() as db:
            row = db.execute("SELECT auto_record FROM record_settings WHERE camera=?", (camera,)).fetchone()
        return bool(row["auto_record"]) if row is not None else True

    def hub(self, camera):
        with self.lock:
            h = self.hubs.get(camera)
            if h is None:
                h = self.hubs[camera] = CameraHub(self, camera)
            return h

    def set_camera_ip(self, camera, ip):
        self.hub(camera).set_ip(ip)

    def notify_motion(self, camera, trigger="pir"):
        return self.hub(camera).trigger_motion(trigger=trigger)

    def latest_preview(self, camera, raw=False):
        with self.lock:
            h = self.hubs.get(camera)
        return h.latest_preview(raw=raw) if h else None

    def stop(self):
        with self.lock:
            items = list(self.hubs.values())
        for h in items:
            h.stop()

    def handle_publish(self, result, effects):
        """Auto-capture a crisp annotated JPEG snapshot when a stranger or restricted zone is confirmed."""
        if not effects or not isinstance(result, dict):
            return None
        cam = result.get("camera_id")
        event = result.get("event_id")
        watch = result.get("watch") or {}
        reasons = list(watch.get("reasons") or [])
        if not cam or not event:
            return None

        reason = None
        if "unknown_person" in reasons:
            reason = "unknown_person"
        elif "restricted_zone" in reasons:
            reason = "restricted_zone"
        else:
            # Also check if an unverified person escalated to an incident alarm (never capture known/pet)
            tracks = watch.get("tracks") or []
            if result.get("decision") == "person" and tracks and not any(t.get("identity") == "known" for t in tracks):
                with self.store.db() as db:
                    inc = db.execute(
                        "SELECT stage,reason FROM incidents WHERE camera=? AND event=?",
                        (cam, event),
                    ).fetchone()
                if inc and inc["stage"] in ("pre", "ring") and inc["reason"] in REASON_LABELS:
                    reason = inc["reason"]
        if not reason:
            return None
        return self.capture_stranger_snapshot(cam, event, result, reason)

    def capture_stranger_snapshot(self, camera, event_id, result, reason="unknown_person"):
        with self.store.db() as db:
            existing = db.execute(
                "SELECT id,filename FROM stranger_photos WHERE camera=? AND event_id=? LIMIT 1",
                (camera, event_id),
            ).fetchone()
            if existing:
                return existing["filename"]

        frames = result.get("frames") or []
        watch = result.get("watch") or {}
        target_idx = watch.get("evidence_index")
        chosen = None
        if target_idx is not None:
            chosen = next((f for f in frames if f.get("index") == target_idx and f.get("status") == "ok"), None)
        if chosen is None:
            chosen = next(
                (f for f in frames if f.get("status") == "ok" and any(d.get("label") == "person" for d in f.get("detections", ()))),
                None,
            )
        if chosen is None:
            chosen = next((f for f in frames if f.get("status") == "ok"), None)

        raw_jpeg = None
        if chosen and chosen.get("file"):
            src_path = self.store.output / camera / event_id / chosen["file"]
            if src_path.is_file():
                raw_jpeg = src_path.read_bytes()
        if raw_jpeg is None:
            prev = self.latest_preview(camera)
            if prev:
                raw_jpeg = prev[0]
        if raw_jpeg is None:
            return None

        now_wall = time.time()
        annotated = annotate_stranger_jpeg(raw_jpeg, chosen, reason, camera, ts=now_wall)
        cam_dir = self.root / camera
        cam_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.fromtimestamp(now_wall).strftime("%Y%m%d_%H%M%S")
        photo_id = f"str_{stamp}_{secrets.token_hex(3)}"
        filename = f"{photo_id}.jpg"
        tmp = cam_dir / f".{filename}.tmp"
        final = cam_dir / filename
        tmp.write_bytes(annotated)
        os.replace(tmp, final)

        # Link snapshot to active recording (or recent clip within 20s, or start a clip)
        h = self.hub(camera)
        rec_id = h.trigger_motion("stranger", now_wall=now_wall)
        if not rec_id:
            with h.lock:
                if h.active_id:
                    rec_id = h.active_id
                elif h.last_finished_id and (now_wall - h.last_finished_at) <= 20.0:
                    rec_id = h.last_finished_id

        label = REASON_LABELS.get(reason, "Cảnh báo người lạ")
        with self.store.db() as db:
            db.execute(
                """INSERT INTO stranger_photos(id,camera,filename,created_at,event_id,recording_id,reason,label)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (photo_id, camera, filename, now_wall, event_id, rec_id or "", reason, label),
            )
            if rec_id:
                db.execute(
                    """UPDATE recordings SET stranger=1,stranger_photo=?,stranger_event=?,stranger_reason=?
                       WHERE id=?""",
                    (filename, event_id, reason, rec_id),
                )
        return filename

    def disk_usage_bytes(self):
        total = 0
        if not self.root.is_dir():
            return 0
        for p in self.root.rglob("*"):
            if p.is_file():
                try:
                    total += p.stat().st_size
                except OSError:
                    pass
        return total

    def enforce_storage_cap(self):
        if self.max_bytes <= 0:
            return
        total = self.disk_usage_bytes()
        if total <= self.max_bytes:
            return
        with self.store.db() as db:
            # Prune oldest non-stranger clips first; only prune oldest stranger clips if still over cap.
            rows = db.execute(
                """SELECT id,camera,filename,stranger_photo,size_bytes FROM recordings
                   WHERE status='ready' ORDER BY stranger ASC, started_at ASC"""
            ).fetchall()
        for row in rows:
            if total <= self.max_bytes:
                break
            fpath = self.root / row["camera"] / row["filename"]
            try:
                sz = fpath.stat().st_size if fpath.is_file() else row["size_bytes"]
                if fpath.is_file():
                    fpath.unlink()
                total = max(0, total - sz)
            except OSError:
                continue
            with self.store.db() as db:
                db.execute("DELETE FROM recordings WHERE id=?", (row["id"],))

    def list_data(self, camera, limit=60):
        h = self.hub(camera)
        st = h.status()
        st["disk_mb"] = round(self.disk_usage_bytes() / (1024 * 1024), 1)
        st["max_gb"] = round(self.max_bytes / (1024 ** 3), 1)
        st["encoder"] = "mp4-h264" if self.ffmpeg_path else "avi-mjpg"
        with self.store.db() as db:
            recs = [
                dict(r)
                for r in db.execute(
                    """SELECT id,camera,filename,started_at,ended_at,duration_s,size_bytes,
                              trigger,stranger,stranger_photo,stranger_event,stranger_reason,status
                       FROM recordings WHERE camera=? ORDER BY started_at DESC LIMIT ?""",
                    (camera, limit),
                ).fetchall()
            ]
            strangers = [
                dict(r)
                for r in db.execute(
                    """SELECT id,camera,filename,created_at,event_id,recording_id,reason,label
                       FROM stranger_photos WHERE camera=? ORDER BY created_at DESC LIMIT ?""",
                    (camera, limit),
                ).fetchall()
            ]
        return {"status": st, "recordings": recs, "strangers": strangers}

    def resolve_video(self, camera, clip_id):
        if not RECORDING_ID_RE.fullmatch(clip_id or ""):
            return None, None
        with self.store.db() as db:
            row = db.execute(
                "SELECT filename,status FROM recordings WHERE id=? AND camera=?",
                (clip_id, camera),
            ).fetchone()
        if not row or row["status"] != "ready":
            return None, None
        name = row["filename"]
        if not MEDIA_NAME_RE.fullmatch(name):
            return None, None
        target = (self.root / camera / name).resolve()
        if not target.is_relative_to(self.root) or not target.is_file():
            return None, None
        mime = "video/mp4" if name.endswith(".mp4") else "video/x-msvideo"
        return target, mime

    def resolve_photo(self, camera, filename):
        if not MEDIA_NAME_RE.fullmatch(filename or "") or not filename.endswith(".jpg"):
            return None
        target = (self.root / camera / filename).resolve()
        if not target.is_relative_to(self.root) or not target.is_file():
            return None
        return target

    def delete_recording(self, camera, clip_id):
        if not RECORDING_ID_RE.fullmatch(clip_id or ""):
            raise ValueError("invalid_recording_id")
        h = self.hub(camera)
        with h.lock:
            if h.active_id == clip_id:
                raise ValueError("recording_in_progress")
        with self.store.db() as db:
            row = db.execute(
                "SELECT filename FROM recordings WHERE id=? AND camera=?",
                (clip_id, camera),
            ).fetchone()
            if not row:
                raise KeyError("not_found")
            target = (self.root / camera / row["filename"]).resolve()
            if target.is_relative_to(self.root) and target.is_file():
                target.unlink()
            db.execute("DELETE FROM recordings WHERE id=? AND camera=?", (clip_id, camera))

    def delete_stranger_photo(self, camera, photo_id):
        if not RECORDING_ID_RE.fullmatch(photo_id or ""):
            raise ValueError("invalid_photo_id")
        with self.store.db() as db:
            row = db.execute(
                "SELECT filename FROM stranger_photos WHERE id=? AND camera=?",
                (photo_id, camera),
            ).fetchone()
            if not row:
                raise KeyError("not_found")
            target = (self.root / camera / row["filename"]).resolve()
            if target.is_relative_to(self.root) and target.is_file():
                target.unlink()
            db.execute("DELETE FROM stranger_photos WHERE id=? AND camera=?", (photo_id, camera))
            db.execute(
                "UPDATE recordings SET stranger_photo='' WHERE camera=? AND stranger_photo=?",
                (camera, row["filename"]),
            )


def serve_media_file(handler, target, mime, download=False):
    """Serve a video/image file with HTTP 206 Partial Content Range support for browser/WebView seeking."""
    from console import reply

    if not target or not target.is_file():
        reply(handler, 404, {"error": "media_not_found"})
        return
    total = target.stat().st_size
    start, end = 0, total - 1
    status = 200
    range_hdr = handler.headers.get("Range", "").strip()
    if range_hdr.startswith("bytes=") and total > 0:
        spec = range_hdr[6:].split(",")[0].strip()
        m = re.fullmatch(r"(\d*)-(\d*)", spec)
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start = int(m.group(1))
                end = int(m.group(2)) if m.group(2) else total - 1
            else:
                suffix = int(m.group(2))
                start = max(0, total - suffix)
                end = total - 1
            if start >= total or start > end:
                handler.send_response(416)
                handler.send_header("Content-Range", f"bytes */{total}")
                handler.send_header("Content-Length", "0")
                handler.end_headers()
                return
            end = min(end, total - 1)
            status = 206

    length = max(0, end - start + 1) if total > 0 else 0
    handler.send_response(status)
    handler.send_header("Content-Type", mime)
    handler.send_header("Accept-Ranges", "bytes")
    handler.send_header("Content-Length", str(length))
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("X-Content-Type-Options", "nosniff")
    if status == 206:
        handler.send_header("Content-Range", f"bytes {start}-{end}/{total}")
    if download:
        handler.send_header("Content-Disposition", f'attachment; filename="{target.name}"')
    handler.end_headers()
    try:
        handler.connection.settimeout(30)
        with target.open("rb") as fh:
            fh.seek(start)
            remaining = length
            while remaining > 0:
                chunk = fh.read(min(65536, remaining))
                if not chunk:
                    break
                handler.wfile.write(chunk)
                remaining -= len(chunk)
    except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
        pass
