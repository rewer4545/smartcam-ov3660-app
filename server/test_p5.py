"""Regression checks for P3 identities, P4 commands and P5 delivery semantics."""
import io
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

import numpy as np

from actions import Store, Notifier
from faces import compare
from watch import face_votes, identity, links, validate_zone

V1 = np.eye(1,128,0,dtype=np.float32).ravel()
V2 = np.eye(1,128,1,dtype=np.float32).ravel()


class RulesTest(unittest.TestCase):
    def test_known_turns_away(self):
        track = {"known":[(1,"A"),(2,"A")], "unknown":[]}
        self.assertEqual(identity(track,2),("known","A"))
        track["known"].append((4,"B"))
        self.assertEqual(identity(track,2),("uncertain",None))

    def test_distinct_strangers_cannot_combine(self):
        track = {"known":[], "unknown":[(1,V1),(3,V2)]}
        self.assertEqual(identity(track,2),("uncertain",None))
        track["unknown"].append((4,V1))
        self.assertEqual(identity(track,2),("unknown",None))

    def test_conflicting_clear_faces_stay_uncertain(self):
        track = {"known": [(1,"A"), (2,"A")], "unknown": [(3,V1), (4,V1)]}
        self.assertEqual(identity(track,2), ("uncertain",None))

    def test_empty_ambiguous_and_missing_faces(self):
        self.assertEqual(compare(V1,{})["vote"],"uncertain")
        self.assertEqual(compare(V1,{"A":[V1],"B":[V1]})["vote"],"uncertain")
        result = face_votes([{"box":[4,4,8,8],"reason":"clear","vector":V1}],
                            [[0,0,12,30],[1,0,14,30]],{"A":np.array([V1,V1])})
        self.assertTrue(all(d["vote"]=="uncertain" for d,_ in result))

    def test_gap_and_ambiguous_crossing(self):
        boxes=[[.2,.3,.4,.6]]
        tracks=[{"box":boxes[0],"last":1}]
        self.assertEqual(links(boxes,tracks,3),{0:0})
        self.assertEqual(links(boxes,tracks,5),{})
        self.assertEqual(links(boxes,tracks*2,2),{})

    def test_invalid_zone(self):
        for rect in ([.4,0,.3,.5],[-.1,.1,.2,.3],[0,0,1,float("nan")],[False,0,1,1]):
            with self.assertRaises(ValueError):
                validate_zone(rect)
        self.assertIsNone(validate_zone(None))


class ActionsTest(unittest.TestCase):
    def setUp(self):
        root=tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root=Path(root.name)
        self.captures=self.root/"captures"
        self.captures.mkdir()
        self.store=Store(self.root/"state",self.captures,("telegram","nodered"))
        self.result={"camera_id":"cam01","event_id":"e1","decision":"person",
                     "frames":[{"index":1,"file":"01.jpg","status":"ok"}],
                     "watch":{"alarm":True,"reasons":["restricted_zone"],"evidence_index":1,"tracks":[]}}

    def start_event(self,source="pir"):
        self.store.begin_upload(self.captures/"cam01"/self.result["event_id"],source)

    def test_replay_legacy_or_archive_cannot_arm(self):
        for source in ("legacy","serial","replay","archive"):
            self.result["event_id"]=source
            if source!="archive": self.start_event(source)
            self.store.publish(self.result,True)
            self.assertEqual(self.store.command("cam01"),("",0))
        with self.store.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM deliveries").fetchone()[0],0)

    def test_race_idempotent_then_silence_and_new_event(self):
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(lambda _: self.start_event(),range(6)))
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(lambda _: self.store.publish(self.result,True),range(6)))
        self.assertGreater(self.store.outputs("cam01")[0],0)
        self.assertEqual(self.store.outputs("cam01")[1],0)
        with self.store.db() as db: db.execute("UPDATE incidents SET ring_at=ring_at-3")
        self.assertGreater(self.store.outputs("cam01")[1],25000)
        self.assertLessEqual(self.store.command("cam01")[1],6000)
        self.assertEqual(len(self.store.recent()[0]["deliveries"]),3)
        self.store.silence("cam01")
        self.store.publish(self.result,True)
        self.assertEqual(self.store.command("cam01"),("",0))
        self.result["event_id"]="e2"
        self.start_event()
        self.store.publish(self.result,True)
        self.assertEqual(self.store.dashboard("cam01")["active"]["event"],"e2")

    def test_archives_and_stale_results(self):
        self.start_event()
        self.store.publish(self.result,False)
        self.assertEqual(self.store.command("cam01"),("",0))
        with self.store.db() as db:
            db.execute("UPDATE events SET first=first-100")
        self.store.publish(self.result,True)
        self.assertEqual(self.store.command("cam01"),("",0))

    def test_telegram_success_429_and_uncertain_delivery(self):
        self.store.channels=("telegram",)
        self.start_event(); self.store.publish(self.result,True)
        def limited(*args):
            raise HTTPError("https://example.invalid",429,"",{},io.BytesIO(b'{"parameters":{"retry_after":2}}'))
        job=self.store.next_job()
        notifier=Notifier(self.store,sender=limited);notifier.process(job)
        self.assertEqual(self.store.recent()[0]["deliveries"][0]["status"],"pending")
        with self.store.db() as db: db.execute("UPDATE deliveries SET due=0")
        def timeout(*args): raise TimeoutError()
        notifier.send=timeout
        notifier.process(self.store.next_job())
        self.assertEqual(self.store.recent()[0]["deliveries"][0]["status"],"unconfirmed")
        self.assertIsNone(self.store.next_job())

    def test_telegram_multipart_at_provider_boundary(self):
        self.store.channels=("telegram",);self.start_event()
        jpg=Path(__file__).with_name("test_frame.jpg").read_bytes()
        (self.captures/"cam01"/"e1"/"01.jpg").write_bytes(jpg)
        self.store.publish(self.result,True);notifier=Notifier(self.store)
        notifier.token="test-only";notifier.chat="1234"
        sent=[]
        def fake(req,timeout):
            sent.append(req)
            return io.BytesIO(b'{"ok":true,"result":{"message_id":4}}')
        with patch("actions.urlopen",fake):
            notifier.process(self.store.next_job())
        self.assertIn(jpg,sent[0].data)
        self.assertIn(b'name="chat_id"',sent[0].data)
        self.assertIn(b'1234',sent[0].data)
        self.assertTrue(sent[0].full_url.endswith("/sendPhoto"))
        self.assertEqual(self.store.recent()[0]["deliveries"][0]["status"],"sent")


if __name__ == "__main__":
    unittest.main()
