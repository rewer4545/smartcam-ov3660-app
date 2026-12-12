"""A–H and the mode matrix through authenticated HTTP, SQLite, tracker and output protocol.
The object detector and face encoder are fixtures. Time advances explicitly.
"""
import http.client
import json
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from actions import Store
from guard import PRE, VERIFY
from mqtt_link import mqtt_command
from p2 import Analyzer,EventWorker
from server import CameraHandler
from watch import Watch

A=np.eye(1,128,0,dtype=np.float32).ravel()
B=np.eye(1,128,1,dtype=np.float32).ravel()

class Scene:
    name="fixture"
    sha256="fixture"
    def detect(self,data):
        v=int(cv2.imdecode(np.frombuffer(data,np.uint8),0)[0,0])
        if v==224:
            return {"width":200,"height":120,"detections":[]}
        label={160:"dog",208:"cat"}.get(v,"person")
        if label in ("dog","cat"):
            box=[20,60,80,115]  # 13.75% of 200x120 frame (normal pet size <= 20%)
        else:
            box=[130,3,190,115] if v==192 else [20,3,100,115]
        return {"width":200,"height":120,"detections":[{"label":label,"box_xyxy":box,"confidence":.99}]}

    def observe(self,image):
        v=int(image[0,0,0])
        if v==96: return []
        x=145 if v==192 else 40
        f={"box":[x,9,x+35,45],"reason":"pose_or_occlusion"}
        if v in (32,64,192): f["vector"]=B if v==64 else A
        return [f]

class Clock:
    def __init__(self): self.now=time.time()
    def time(self): return self.now

class Quiet(CameraHandler):
    def log_message(self,*args): pass

class Workflow(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root=Path(temp.name)
        self.out=root/"captures";self.out.mkdir()
        self.store=Store(root/"state",self.out)
        self.clock=Clock()
        for module in ("actions.time","guard.time","mqtt_link.time"):
            context=patch(module,self.clock);context.start();self.addCleanup(context.stop)
        scene=Scene()
        watch=Watch.__new__(Watch);watch.faces=scene;watch.store=self.store
        watch.snapshot=lambda cam: ({"zone":self.store.zone(cam)},{"A":np.array([A,A])})
        self.worker=EventWorker(Analyzer(scene,5,2,.45,watch,True),[])
        self.worker.thread.start();self.addCleanup(self.worker.stop)
        self.http=ThreadingHTTPServer(("127.0.0.1",0),Quiet)
        self.http.token=b"integration-token-01"; self.http.output=self.out
        self.http.control=self.store; self.http.p2_worker=self.worker; self.http.session="test-cookie"
        t=threading.Thread(target=self.http.serve_forever,kwargs={"poll_interval":.02});t.start()
        self.addCleanup(self.http.server_close);self.addCleanup(t.join);self.addCleanup(self.http.shutdown)
        self.serial=0

    def req(self,method,route,body=None,**headers):
        h={"X-Camera-Id":"cam01","X-Camera-Token":"integration-token-01","X-Output-Protocol":"2",**headers}
        conn=http.client.HTTPConnection("127.0.0.1",self.http.server_port,timeout=3)
        try:
            conn.request(method,route,body,h);res=conn.getresponse();return res.status,res.read().decode()
        finally: conn.close()

    def upload(self,v,i,source,event):
        img=np.full((120,200,3),v,dtype=np.uint8);jpeg=cv2.imencode(".jpg",img)[1].tobytes()
        return self.req("POST","/api/frames",jpeg,**{"Content-Type":"image/jpeg","X-Trigger":source,
                    "X-Event-Id":event,"X-Frame-Index":str(i)})[0]

    def burst(self,values,source="pir",event=None):
        self.serial+=1;event=event or "event"+str(self.serial)
        for i in (1,3,2,4,5): self.assertEqual(self.upload(values[i-1],i,source,event),201)
        for _ in range(300):
            r=next((r for r in self.store.recent() if r["event"]==event and r["report"]),None)
            if r: return r
            time.sleep(.01)
        self.fail("Missing analysis "+event)

    def poll(self):
        code,body=self.req("GET","/api/outputs")
        self.assertEqual(code,200)
        l,s,t,m,v=body.split(",")
        return int(l),int(s),t,m,int(v)

    def test_mode_matrix_A_B_C_G_H(self):
        for mode in ("away","night","home","disarmed"):
            for name,values,zone in (("A",[64]*5,False),("B",[32]*5,False),("C",[32]*5,True),("G",[160]*5,False),("H",[64]*5,False)):
                with self.subTest(mode=mode,case=name):
                    self.store.silence("cam01");self.store.operator("cam01","arm_mode",mode)
                    self.clock.now+=1;self.store.set_zone("cam01",[0,0,1,1] if zone else None)
                    self.burst(values,"serial" if name=="H" else "pir")
                    alarm=name in ("A","C") and mode!="disarmed"
                    l,s,_,_,_=self.poll();self.assertEqual(l>0,alarm);self.assertEqual(s,0)
                    self.clock.now+=PRE.get(mode, max(PRE.values()))+0.1;self.assertEqual(self.poll()[1]>0,alarm)

    def test_mask_hat_single_face_D_E_F_all_modes(self):
        for mode in ("away","night","home","disarmed"):
            for frames in ([96]*5,[128]*5,[96,64,96,96,96]):
                self.store.silence("cam01");self.store.operator("cam01","arm_mode",mode);self.clock.now+=1
                self.burst(frames);alarm=mode in ("away","night");self.assertEqual(self.poll()[0]>0,alarm)
                self.clock.now+=VERIFY;self.assertEqual(self.poll()[1],0)
                self.clock.now+=PRE.get(mode, max(PRE.values()))+0.1;self.assertEqual(self.poll()[1]>0,alarm)
                row=self.store.recent()[0]
                self.assertEqual(row["report"]["tracks"][0]["identity"],"uncertain")
                if alarm:self.assertEqual(row["reason"],"unverified_person")

    def test_unclassified_pir_retries_then_clears_for_pet(self):
        first=self.burst([224]*5)
        self.assertEqual(first["stage"],"check")
        light,siren,ticket,*_=self.poll()
        self.assertEqual((light,siren),(0,0))
        self.assertNotEqual(ticket,"-")
        self.burst([160]*5,"retry",ticket)
        root=next(r for r in self.store.recent() if r["event"]==first["event"])
        self.assertEqual(root["stage"],"cleared")
        self.assertEqual(self.poll()[:3],(0,0,"-"))

    def test_two_pet_bursts_match_or_notify_without_a_siren(self):
        self.store.channels=("sms",)
        for retry,stage in ((160,"cleared"),(208,"unclassified")):
            root=self.burst([160]*5)
            light,siren,ticket,*_=self.poll()
            self.assertEqual((root["stage"],root["reason"],light,siren),("check","verify_pet",0,0))
            self.assertNotEqual(ticket,"-")
            self.burst([retry]*5,"retry",ticket)
            record=next(r for r in self.store.recent() if r["event"]==root["event"])
            self.assertEqual(record["stage"],stage)
            with self.store.db() as db:
                jobs=db.execute("SELECT kind,payload FROM deliveries WHERE event=?",(root["event"],)).fetchall()
            if retry==208:
                self.assertEqual(record["reason"],"pet_disagreement")
                self.assertEqual([(j["kind"],json.loads(j["payload"])["alarm"]) for j in jobs],[("unclear_motion",False)])
            else:
                self.assertEqual(jobs,[])
            self.clock.now+=25
            self.assertEqual(self.poll()[:3],(0,0,"-"))

    def test_pet_without_second_burst_and_pet_in_home(self):
        self.store.channels=("sms",)
        root=self.burst([160]*5)
        self.assertNotEqual(self.poll()[2],"-")
        self.clock.now+=VERIFY+1
        self.assertEqual(self.poll()[:3],(0,0,"-"))
        row=next(r for r in self.store.recent() if r["event"]==root["event"])
        self.assertEqual((row["stage"],row["deliveries"]),("pet_unchecked",[]))
        self.store.operator("cam01","arm_mode","home")
        self.burst([160]*5)
        self.assertEqual(self.poll()[:3],(0,0,"-"))

    def test_unclassified_sends_one_information_notice_per_minute(self):
        self.store.channels=("sms","telegram")
        for _ in range(2):
            first=self.burst([224]*5)
            self.burst([224]*5,"retry",self.poll()[2])
            root=next(r for r in self.store.recent() if r["event"]==first["event"])
            self.assertEqual(root["stage"],"unclassified")
            self.assertEqual(self.poll()[:3],(0,0,"-"))
            self.clock.now+=10
        with self.store.db() as db:
            items=db.execute("SELECT channel,payload FROM deliveries WHERE kind='unclear_motion'").fetchall()
        self.assertCountEqual([r[0] for r in items],["sms","telegram"])
        self.assertTrue(all(not json.loads(r[1])["alarm"] for r in items))

    def test_weak_person_requires_two_different_images_across_bursts(self):
        for retry_value,expected in ((64,"unclassified"),(32,"verify")):
            with self.subTest(retry_value=retry_value):
                first=self.burst([224,224,64,224,224])
                self.burst([224,224,retry_value,224,224],"retry",self.poll()[2])
                root=next(r for r in self.store.recent() if r["event"]==first["event"])
                self.assertEqual(root["stage"],expected)
                self.clock.now+=VERIFY
                self.assertEqual(self.poll()[1],0)
                self.clock.now+=PRE["away"]+0.1
                self.assertEqual(self.poll()[1]>0,expected=="verify")
                self.store.silence("cam01")
                self.clock.now+=61

    def test_retry_known_cancels_only_matching_occupant(self):
        self.burst([128]*5)
        first=self.poll()[2];self.assertNotEqual(first,"-")
        self.assertEqual(self.upload(32,1,"retry","orphan"),409)
        self.burst([192]*5,"retry",first)  # a different location cannot clear the subject
        self.clock.now+=VERIFY;self.assertEqual(self.poll()[1],0)
        second=self.poll()[2];self.assertNotIn(second,("-",first))
        self.burst([32]*5,"retry",second);self.clock.now+=PRE["away"]+1
        self.assertEqual(self.poll()[1],0)
        root=next(r for r in self.store.recent() if r["event"]=="event1")
        self.assertEqual(root["stage"],"known")
        self.assertEqual(self.upload(32,1,"retry",second),409)

    def test_silence_hold_cutoff_and_offline_restore(self):
        self.burst([64]*5);self.clock.now+=PRE["away"]+0.1
        self.assertGreater(self.poll()[1],29000)
        self.clock.now+=15;self.assertGreater(self.poll()[1],14000)
        fresh=Store(self.store.path.parent,self.out);self.assertEqual(fresh.mode("cam01"),"away")
        fresh.silence("cam01");self.assertEqual(self.poll()[1],0)
        self.burst([64]*5);self.clock.now+=PRE["away"]
        self.assertGreater(self.poll()[1],29000)
        self.clock.now+=31;self.assertEqual(self.poll()[1],0)
        self.burst([64]*5);self.store.silence("cam01");self.clock.now+=PRE["away"]+1
        self.assertEqual(self.poll()[1],0)

    def test_command_expiry_idempotency_and_stop(self):
        data={"id":"unique_123","at":self.clock.now}
        self.assertTrue(mqtt_command(self.store,"cam01","siren_test",data))
        self.clock.now+=1;self.assertFalse(mqtt_command(self.store,"cam01","siren_test",data))
        self.assertLessEqual(self.poll()[1],2000)
        with self.assertRaises(ValueError):mqtt_command(self.store,"cam01","siren_test",data,True)
        self.clock.now+=25
        with self.assertRaises(ValueError):mqtt_command(self.store,"cam01","arm_mode",dict(data,value="disarmed"),True)
        self.assertEqual(self.poll()[3],"away")

    def test_offline_notice_once_per_outage(self):
        self.poll();self.clock.now+=31;self.store.tick();self.store.tick()
        self.poll();self.clock.now+=31;self.store.tick()
        with self.store.db() as db:self.assertEqual(db.execute("SELECT COUNT(*) FROM notices").fetchone()[0],2)

    def test_late_mode_and_test_after_stop(self):
        self.store.operator("cam01","arm_mode","home")
        older=self.clock.now-1
        self.assertFalse(mqtt_command(self.store,"cam01","arm_mode",{"id":"old_mode_id","at":older,"value":"away"},True))
        self.store.silence("cam01")
        self.assertFalse(mqtt_command(self.store,"cam01","siren_test",{"id":"old_test_id","at":older}))
        self.assertEqual(self.poll()[3],"home")
        self.assertEqual(self.poll()[1],0)

    def test_known_plus_one_frame_isolated_detection(self):
        from guard import candidate
        scene={"watch":{"tracks":[{"identity":"known","frames":[1,2,3]},{"identity":"uncertain","frames":[4]}],"reasons":[]},
               "decision":"person","settings":{"min_hits":2}}
        self.assertIsNone(candidate(scene))
        scene["watch"]["tracks"][1]["frames"].append(5)
        self.assertEqual(candidate(scene),"unverified_person")
