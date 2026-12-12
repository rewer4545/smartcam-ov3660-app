import base64
import io
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs

import cv2
import numpy as np

from actions import Notifier, Store, ZoneChanged
from scene import SceneMonitor,signature
from sms import Sms

class Work:
    analyzer=SimpleNamespace(settings={"expected_frames":5})
    def __init__(self): self.paths=[]
    def frame_arrived(self,path):self.paths.append(path)

def jpeg(pixels):
    large=cv2.resize(pixels,(320,240),interpolation=cv2.INTER_NEAREST)
    return cv2.imencode(".jpg",large,[cv2.IMWRITE_JPEG_QUALITY,42])[1].tobytes()

class CameraChanges(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        self.store=Store(root/"state",root/"captures")
        self.work=Work()
        self.monitor=SceneMonitor(self.store,self.work)
        self.bg=np.random.default_rng(8).integers(30,215,(24,32),dtype=np.uint8)
        self.seq=0
        self.boot="1234567890abcdef"

    def sample(self,data,clock=None):
        self.seq+=1
        self.monitor.ingest("cam01",self.boot,self.seq,jpeg(data),self.seq if clock is None else clock)

    def kinds(self):
        with self.store.db() as db:
            return [row[0] for row in db.execute("SELECT kind FROM notices ORDER BY id")]

    def test_motion_from_real_jpegs_without_pir(self):
        for _ in range(3):self.sample(self.bg)
        for i in range(7):
            frame=self.bg.copy();frame[4:14,3+i:10+i]=240
            self.sample(frame)
        self.assertEqual(len(self.work.paths),5)
        self.assertEqual(self.store.recent()[0]["source"],"vision")
        self.assertEqual(self.kinds(),[])

    def test_vision_incident_can_alert_but_has_no_siren_lease(self):
        now=time.time()
        with self.store.db() as db:
            db.execute("INSERT INTO events(camera,event,source,live,first) VALUES ('cam01','visual','vision',1,?)",(now,))
            db.execute("INSERT INTO incidents(camera,event,stage,reason,verify_at,ring_at,end_at) VALUES ('cam01','visual','pre','unknown_person',?,?,?)",(now-5,now-1,now+29))
        light,siren,*_=self.store.outputs("cam01")
        self.assertGreater(light,0);self.assertEqual(siren,0)
        self.assertEqual(self.store.dashboard("cam01")["active"]["source"],"vision")

    def test_cover_is_debounced_survives_restart_and_rearms(self):
        for _ in range(4):self.sample(self.bg)
        cover=np.zeros_like(self.bg)
        for _ in range(8):self.sample(cover)
        self.assertEqual(self.kinds(),[])
        for _ in range(8):self.sample(cover)
        self.assertEqual(self.kinds(),["scene_obscured"])
        self.monitor=SceneMonitor(self.store,self.work)
        for _ in range(11):self.sample(cover)
        self.assertEqual(self.kinds(),["scene_obscured"])
        for _ in range(4):self.sample(self.bg)
        for _ in range(11):self.sample(cover)
        self.assertEqual(self.kinds(),["scene_obscured","scene_obscured"])

    def test_shift_and_relearn_with_no_alarm_on_normal_exposure_change(self):
        for _ in range(4):self.sample(self.bg)
        for _ in range(12):self.sample(self.bg+15)
        self.assertEqual(self.kinds(),[])
        shifted=np.roll(self.bg,10,axis=1)
        for _ in range(11):self.sample(shifted)
        self.assertEqual(self.kinds(),["scene_shifted"])
        self.monitor.reset("cam01")
        for _ in range(5):self.sample(shifted)
        self.assertEqual(self.store.dashboard("cam01")["scene"]["issue"],"")
        self.assertTrue(self.store.dashboard("cam01")["scene"]["ready"])

    def test_missing_samples_dont_confirm_tamper(self):
        for _ in range(4):self.sample(self.bg)
        dark=np.zeros_like(self.bg)
        for t in [6.,12.,18.,24.,30.]: self.sample(dark,t)
        self.assertEqual(self.kinds(),[])

    def test_disarmed_and_repeated_seq_never_open_visual_incidents(self):
        self.store.operator("cam01","arm_mode","disarmed")
        for i in range(15):self.sample(self.bg if i<5 else np.zeros_like(self.bg))
        self.assertEqual(self.kinds(),[]);self.assertFalse(self.work.paths)
        self.store.operator("cam01","arm_mode","away")
        for t in range(18,35):self.monitor.ingest("cam01",self.boot,1,jpeg(self.bg),t)
        self.assertEqual(self.kinds(),[])
        with self.assertRaises(ValueError):signature(b"not a JPEG")

    def test_zone_version_protects_concurrent_edits(self):
        rect=[.1,.2,.7,.9]
        self.assertEqual(self.store.set_zone("cam01",rect,0),{"rect":rect,"version":1})
        with self.assertRaises(ZoneChanged):self.store.set_zone("cam01",None,0)
        with self.assertRaises(ValueError):self.store.set_zone("cam01",[.8,.8,.1,.1],1)
        self.assertEqual(self.store.zone("cam01"),rect)
        self.store.set_zone("cam01",None,1)
        self.assertEqual(self.store.zone_state("cam01")["version"],2)

class SmsChecks(unittest.TestCase):
    def setUp(self):
        self.service=Sms("AC"+"a"*32,"test-only","+84900000000","","MG"+"b"*32)

    def test_request_and_real_delivery_status_distinction(self):
        for state,verdict in (("queued","accepted"),("delivered","delivered"),("undelivered","failed")):
            ack=io.BytesIO(json.dumps({"sid":"SM"+"e"*32,"status":state}).encode())
            with patch("sms.urlopen",return_value=ack) as send:
                self.assertEqual(self.service.send("Có người ở cửa"),verdict)
            req=send.call_args.args[0];body=parse_qs(req.data.decode())
            self.assertEqual(body["MessagingServiceSid"],["MG"+"b"*32]);self.assertNotIn("From",body)
            self.assertEqual(body["Body"],["Có người ở cửa"])
            self.assertEqual(base64.b64decode(req.get_header("Authorization").split()[1]).decode(),self.service.sid+":test-only")

    def test_partial_configuration_is_reported(self):
        with patch.dict(os.environ,{"SMS_TO":"+84900000000"},clear=True):
            with self.assertRaises(ValueError):Sms.configured()

    def test_no_duplicate_sms_after_uncertain_delivery_and_no_sms_on_observation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);store=Store(root/"s",root/"c",("sms",));now=time.time()
            with store.db() as db:
                db.execute("INSERT INTO events(camera,event,source,live,first) VALUES ('cam01','alert','pir',1,?)",(now,))
                for kind in ("observation","verify","alarm"):
                    store.queue(db,"cam01","alert",kind,{"reasons":["unknown_person"],"p2":"person"},now)
            with patch.dict(os.environ,{},clear=True):
                notifier=Notifier(store)
            notifier.sms=self.service
            with patch("sms.urlopen",side_effect=TimeoutError):
                notifier.process(store.next_job())
            self.assertIsNone(store.next_job())
            self.assertEqual(store.recent()[0]["deliveries"][0]["status"],"unconfirmed")
            with store.db() as db:
                db.execute("INSERT INTO notices(camera,kind,at) VALUES ('cam01','scene_obscured',?)",(now,))
            with patch.object(self.service,"send",return_value="accepted") as sender:
                self.assertTrue(notifier.send_notice())
                self.assertFalse(notifier.send_notice())
                self.assertIn("ống kính",sender.call_args.args[0])
