"""Tests for Single-Pull Stream Hub, continuous motion MP4 recorder, stranger snapshots, and playback APIs."""
import http.client
import json
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

import cv2
import numpy as np

from actions import Store
from recorder import RecordingManager
from server import CameraHandler


def make_jpeg(seed=0, bright=False):
    rng = np.random.default_rng(seed)
    img = rng.integers(30, 120, (120, 160, 3), dtype=np.uint8)
    if bright:
        img[20:100, 30:130] = (230, 235, 240)
    ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 70])
    assert ok
    return buf.tobytes()


class QuietHandler(CameraHandler):
    def log_message(self, *args):
        pass


class RecorderCoreTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.captures = self.root / "captures"
        self.captures.mkdir()
        self.recordings = self.root / "recordings"
        self.store = Store(self.root / "state", self.captures)
        self.mgr = RecordingManager(
            self.store,
            self.recordings,
            token=b"test-token-123456",
            auto_pull=False,
            post_motion_seconds=1.2,
            max_clip_seconds=60.0,
            max_gb=0.5,
        )
        self.addCleanup(self.mgr.stop)

    def test_motion_stream_records_video_with_prebuffer_and_finalizes(self):
        hub = self.mgr.hub("cam01")
        calm = make_jpeg(1, bright=False)
        moving1 = make_jpeg(2, bright=True)
        moving2 = make_jpeg(3, bright=True)

        t = 100.0
        wall = 1700000000.0
        # 4 calm frames establish baseline + pre-buffer
        for i in range(4):
            hub.ingest_frame(calm, now_mono=t + i * 0.5, now_wall=wall + i * 0.5)
        self.assertFalse(hub.status()["recording"])

        # 2 consecutive changed frames trigger continuous motion recording
        hub.ingest_frame(moving1, now_mono=t + 2.5, now_wall=wall + 2.5)
        hub.ingest_frame(moving2, now_mono=t + 3.0, now_wall=wall + 3.0)
        self.assertTrue(hub.status()["recording"])
        active_id = hub.status()["active_id"]
        self.assertIsNotNone(active_id)

        # Feed a few more frames during motion
        for k in range(4):
            hub.ingest_frame(moving2, now_mono=t + 3.1 + k * 0.1, now_wall=wall + 3.1 + k * 0.1)

        # Return to calm (person leaves -> still counts as motion), then stay calm past post_motion_seconds -> finalizes
        hub.ingest_frame(calm, now_mono=t + 4.0, now_wall=wall + 4.0)
        hub.ingest_frame(calm, now_mono=t + 5.5, now_wall=wall + 5.5)
        self.assertFalse(hub.status()["recording"])

        data = self.mgr.list_data("cam01")
        self.assertEqual(len(data["recordings"]), 1)
        rec = data["recordings"][0]
        self.assertEqual(rec["id"], active_id)
        self.assertEqual(rec["status"], "ready")
        self.assertGreater(rec["size_bytes"], 500)
        target, mime = self.mgr.resolve_video("cam01", active_id)
        self.assertIsNotNone(target)
        self.assertTrue(target.is_file())
        self.assertIn(mime, ("video/mp4", "video/x-msvideo"))

    def test_stranger_confirmation_captures_annotated_photo_and_ignores_known_or_pet(self):
        self.store.on_publish = self.mgr.handle_publish
        hub = self.mgr.hub("cam01")
        frame_jpg = make_jpeg(9, bright=True)
        hub.ingest_frame(frame_jpg, now_mono=10.0, now_wall=time.time())

        # 1. Known person -> NO stranger photo
        known_dir = self.captures / "cam01" / "ev_known"
        self.store.begin_upload(known_dir, "pir")
        (known_dir / "01.jpg").write_bytes(frame_jpg)
        self.store.publish(
            {
                "camera_id": "cam01",
                "event_id": "ev_known",
                "decision": "person",
                "complete": True,
                "frames": [{"index": 1, "file": "01.jpg", "status": "ok", "detections": []}],
                "watch": {"alarm": False, "reasons": [], "evidence_index": None, "tracks": [{"id": 1, "identity": "known", "name": "An"}]},
            },
            effects=True,
        )
        self.assertEqual(len(self.mgr.list_data("cam01")["strangers"]), 0)

        # 2. Pet only -> NO stranger photo
        pet_dir = self.captures / "cam01" / "ev_pet"
        self.store.begin_upload(pet_dir, "pir")
        (pet_dir / "01.jpg").write_bytes(frame_jpg)
        self.store.publish(
            {
                "camera_id": "cam01",
                "event_id": "ev_pet",
                "decision": "pet_only",
                "complete": True,
                "frames": [{"index": 1, "file": "01.jpg", "status": "ok", "detections": []}],
                "watch": {"alarm": False, "reasons": [], "evidence_index": None, "tracks": []},
            },
            effects=True,
        )
        self.assertEqual(len(self.mgr.list_data("cam01")["strangers"]), 0)

        # 3. Confirmed stranger -> captures annotated JPEG & links to recording
        str_dir = self.captures / "cam01" / "ev_stranger"
        self.store.begin_upload(str_dir, "pir")
        (str_dir / "01.jpg").write_bytes(frame_jpg)
        self.store.publish(
            {
                "camera_id": "cam01",
                "event_id": "ev_stranger",
                "decision": "person",
                "complete": True,
                "frames": [
                    {
                        "index": 1,
                        "file": "01.jpg",
                        "status": "ok",
                        "detections": [
                            {
                                "label": "person",
                                "box_xyxy": [20, 10, 120, 110],
                                "face": {"vote": "unknown", "face_box": [45, 18, 95, 68]},
                            }
                        ],
                    }
                ],
                "watch": {
                    "alarm": True,
                    "reasons": ["unknown_person"],
                    "evidence_index": 1,
                    "tracks": [{"id": 1, "identity": "unknown", "name": None}],
                },
            },
            effects=True,
        )
        data = self.mgr.list_data("cam01")
        self.assertEqual(len(data["strangers"]), 1)
        snap = data["strangers"][0]
        self.assertEqual(snap["reason"], "unknown_person")
        self.assertEqual(snap["event_id"], "ev_stranger")
        photo_path = self.mgr.resolve_photo("cam01", snap["filename"])
        self.assertIsNotNone(photo_path)
        self.assertTrue(photo_path.read_bytes().startswith(b"\xff\xd8\xff"))
        # Also tagged on active recording
        self.assertTrue(any(r["stranger"] == 1 and r["stranger_photo"] == snap["filename"] for r in data["recordings"]))

    def test_storage_cap_prunes_normal_clips_before_stranger_clips(self):
        cam_dir = self.recordings / "cam01"
        cam_dir.mkdir(parents=True, exist_ok=True)
        self.mgr.max_bytes = 2500
        # Create 3 clips (1000 bytes each): oldest is stranger, 2nd & 3rd are normal
        files = [
            ("rec_old_stranger", 100.0, 1),
            ("rec_norm_1", 200.0, 0),
            ("rec_norm_2", 300.0, 0),
        ]
        with self.store.db() as db:
            for cid, ts, is_str in files:
                p = cam_dir / f"{cid}.mp4"
                p.write_bytes(b"0" * 1000)
                db.execute(
                    """INSERT INTO recordings(id,camera,filename,started_at,ended_at,duration_s,size_bytes,trigger,stranger,status)
                       VALUES (?,?,?,?,?,5.0,1000,'motion',?,'ready')""",
                    (cid, "cam01", p.name, ts, ts + 5, is_str),
                )
        self.mgr.enforce_storage_cap()
        ids = {r["id"] for r in self.mgr.list_data("cam01")["recordings"]}
        # Normal clip rec_norm_1 deleted first; older stranger clip preserved!
        self.assertIn("rec_old_stranger", ids)
        self.assertNotIn("rec_norm_1", ids)
        self.assertIn("rec_norm_2", ids)


class RecorderHttpApiTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        captures = root / "captures"
        captures.mkdir()
        self.store = Store(root / "state", captures)
        self.mgr = RecordingManager(self.store, root / "recordings", token=b"secret-token-98765432", auto_pull=False)
        self.addCleanup(self.mgr.stop)
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), QuietHandler)
        self.http.token = b"secret-token-98765432"
        self.http.output = captures
        self.http.control = self.store
        self.http.session = "pc-session"
        self.http.mobile_session = "mob-session"
        self.http.recorder = self.mgr
        t = threading.Thread(target=self.http.serve_forever, kwargs={"poll_interval": 0.02})
        t.start()
        self.addCleanup(self.http.server_close)
        self.addCleanup(t.join)
        self.addCleanup(self.http.shutdown)

    def req(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.http.server_port, timeout=5)
        try:
            conn.request(method, path, body, headers or {})
            res = conn.getresponse()
            return res.status, dict(res.getheaders()), res.read()
        finally:
            conn.close()

    def test_manual_record_range_video_photo_and_delete_on_pc_and_mobile(self):
        pc_hdr = {"Cookie": "cam_session=pc-session", "Content-Type": "application/json"}
        mob_hdr = {"X-Camera-Token": "secret-token-98765432", "Content-Type": "application/json"}

        # Unauthorized blocked
        self.assertEqual(self.req("GET", "/console/recordings?camera=cam01")[0], 401)
        self.assertEqual(self.req("GET", "/mobile/recordings?camera=cam01")[0], 401)

        # Start manual recording via PC API, feed frames, stop via Mobile API
        hub = self.mgr.hub("cam01")
        jpg = make_jpeg(4, bright=True)
        code, _, raw = self.req("POST", "/console/recordings/control", json.dumps({"camera": "cam01", "action": "start"}), pc_hdr)
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(raw)["status"]["manual_recording"])

        now_m = time.monotonic()
        now_w = time.time()
        for i in range(6):
            hub.ingest_frame(jpg, now_mono=now_m + i * 0.05, now_wall=now_w + i * 0.05)

        # Preview fallback works from Stream Hub
        pcode, _, pbody = self.req("GET", "/mobile/preview?camera=cam01", headers=mob_hdr)
        self.assertEqual(pcode, 200)
        self.assertTrue(pbody.startswith(b"\xff\xd8\xff"))

        code, _, raw = self.req("POST", "/mobile/recordings/control", json.dumps({"camera": "cam01", "action": "stop"}), mob_hdr)
        self.assertEqual(code, 200)
        self.assertFalse(json.loads(raw)["status"]["recording"])

        # List recordings & test 206 Partial Content byte-range streaming
        code, _, raw = self.req("GET", "/mobile/recordings?camera=cam01", headers=mob_hdr)
        self.assertEqual(code, 200)
        recs = json.loads(raw)["recordings"]
        self.assertEqual(len(recs), 1)
        cid = recs[0]["id"]

        rcode, rhdr, rbody = self.req(
            "GET",
            f"/mobile/recordings/video?camera=cam01&id={cid}",
            headers={"X-Camera-Token": "secret-token-98765432", "Range": "bytes=0-127"},
        )
        self.assertEqual(rcode, 206)
        self.assertEqual(len(rbody), 128)
        self.assertEqual(rhdr.get("Accept-Ranges"), "bytes")
        self.assertTrue(rhdr.get("Content-Range", "").startswith("bytes 0-127/"))

        # Delete via PC API
        dcode, _, _ = self.req("POST", "/console/recordings/delete", json.dumps({"camera": "cam01", "id": cid}), pc_hdr)
        self.assertEqual(dcode, 200)
        code, _, raw = self.req("GET", "/console/recordings?camera=cam01", headers={"Cookie": "cam_session=pc-session"})
        self.assertEqual(len(json.loads(raw)["recordings"]), 0)

    def test_live_person_bounding_box_overlay_and_raw_preview_separation(self):
        class FakeDetector:
            def try_detect(self, data):
                return {
                    "width": 160,
                    "height": 120,
                    "detections": [
                        {"label": "person", "confidence": 0.91, "box_xyxy": [20, 15, 110, 115]},
                    ],
                }

        self.mgr.detector = FakeDetector()
        hub = self.mgr.hub("cam01")
        # Plain dark frame so colored bounding box pixels stand out unmistakably
        plain = cv2.imencode(".jpg", np.full((120, 160, 3), 20, dtype=np.uint8), [int(cv2.IMWRITE_JPEG_QUALITY), 90])[1].tobytes()
        now_m = time.monotonic()
        items = hub.run_overlay_once(plain, seq=1, now_mono=now_m)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["kind"], "person")

        hub.ingest_frame(plain, now_mono=now_m + 0.05, now_wall=time.time())
        mob_hdr = {"X-Camera-Token": "secret-token-98765432"}

        # Default preview includes drawn bounding box (much brighter pixels on box border)
        code_ann, _, body_ann = self.req("GET", "/mobile/preview?camera=cam01", headers=mob_hdr)
        self.assertEqual(code_ann, 200)
        img_ann = cv2.imdecode(np.frombuffer(body_ann, dtype=np.uint8), cv2.IMREAD_COLOR)
        self.assertGreater(int(img_ann.max()), 180)

        # ?raw=1 returns untouched raw frame for face enrollment & zone editor
        code_raw, _, body_raw = self.req("GET", "/mobile/preview?camera=cam01&raw=1", headers=mob_hdr)
        self.assertEqual(code_raw, 200)
        self.assertEqual(body_raw, plain)
        img_raw = cv2.imdecode(np.frombuffer(body_raw, dtype=np.uint8), cv2.IMREAD_COLOR)
        self.assertLess(int(img_raw.max()), 40)


if __name__ == "__main__":
    unittest.main(verbosity=2)
