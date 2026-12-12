import contextlib
import csv
import io
import os
import tempfile
import time
import unittest
from pathlib import Path

from actions import Store
from maintenance import Maintenance
from thuc_dia import DAYS, TRIAL, grade, template

class FieldTools(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)

    def write_csv(self, name, fields, rows):
        path=self.path/name
        template(path,fields)
        with path.open("a",encoding="utf-8",newline="") as handle:
            csv.DictWriter(handle,fieldnames=fields).writerows(rows)
        return path

    def test_missing_expected_notice_includes_misses(self):
        row=dict(session="test-day",split="test",event="p1",subject="visitor-01",truth="stranger",
                 lighting="day",distance_m="2",mode="away",detected_person="1",identified_as="unknown",
                 pre_started="1",cancelled_known="0",siren="1",latency_trial="1",pir_light_s="2")
        trials=self.write_csv("trials.csv",TRIAL,[row,dict(row,event="p2",pir_notice_s="3")])
        days=self.write_csv("days.csv",DAYS,[])
        buf=io.StringIO()
        with contextlib.redirect_stdout(buf):
            grade(trials,days)
        self.assertIn("pir_notice_s: nhận 1/2, thiếu 1",buf.getvalue())
        self.assertIn("Chưa đủ mẫu",buf.getvalue())

    def test_recording_session_cannot_be_in_two_splits(self):
        trials=self.write_csv("trials.csv",TRIAL,[
            dict(session="same",event="one",split="enroll"),dict(session="same",event="two",split="test")])
        days=self.write_csv("days.csv",DAYS,[])
        with self.assertRaisesRegex(ValueError,"cùng buổi"):
            grade(trials,days)

    def test_retention_keeps_pending_foreign_and_recent_files(self):
        captures=self.path/"captures"
        store=Store(self.path/"state",captures)
        old=time.time()-40*86400
        for name in ("old","pending","foreign","recent","partial"):
            folder=captures/"cam01"/name
            folder.mkdir(parents=True)
            stamp=time.time() if name=="recent" else old
            names=["01.jpg"] if name=="partial" else ["01.jpg","analysis.json"]
            if name=="foreign":names.append("my-notes.txt")
            for file in names:
                p=folder/file
                p.write_bytes(b"sample")
                os.utime(p,(stamp,stamp))
            with store.db() as db:
                db.execute("INSERT INTO events(camera,event,source,live,first) VALUES ('cam01',?,'replay',0,?)",(name,stamp))
                if name=="pending":
                    db.execute("INSERT INTO deliveries(camera,event,channel,kind,status) VALUES ('cam01',?,'telegram','alarm','pending')",(name,))
        m=Maintenance(store)
        m.days=30
        m.purge()
        self.assertEqual({p.name for p in (captures/"cam01").iterdir()},{"pending","foreign","recent","partial"})
        self.assertTrue((captures/"cam01"/"foreign"/"my-notes.txt").exists())
        with store.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM events").fetchone()[0],4)
