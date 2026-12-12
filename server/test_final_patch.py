"""Regression tests for the final false-alarm hardening and optimization patch."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from actions import Store
from detector import suppress_pet_person_overlap
from faces import KNOWN, MIN_DETAIL, MIN_FACE, UNKNOWN
from guard import candidate


class Clock:
    def __init__(self):
        self.now = time.time()

    def time(self):
        return self.now


class FinalPatchTest(unittest.TestCase):
    def test_security_face_constants_unchanged(self):
        self.assertEqual((MIN_FACE, MIN_DETAIL, KNOWN, UNKNOWN), (56, 35.0, 0.45, 0.25))

    def test_suppresses_weak_duplicate_person_on_small_pet_box(self):
        # 800x600 = 480,000; pet box 200x200 = 40,000 (8.3% <= 20%), high IoU with weak person anchor
        dets = [
            {"label": "cat", "confidence": 0.78, "box_xyxy": [100, 200, 300, 400]},
            {"label": "person", "confidence": 0.50, "box_xyxy": [105, 198, 298, 402]},
        ]
        out = suppress_pet_person_overlap(dets, 800, 600)
        self.assertEqual([d["label"] for d in out], ["cat"])

    def test_preserves_person_next_to_pet_and_oversized_pet_and_close_scores(self):
        # 1. Person standing next to dog (disjoint boxes -> keep both)
        side_by_side = [
            {"label": "dog", "confidence": 0.85, "box_xyxy": [50, 300, 200, 450]},
            {"label": "person", "confidence": 0.50, "box_xyxy": [350, 100, 550, 550]},
        ]
        self.assertEqual(len(suppress_pet_person_overlap(side_by_side, 800, 600)), 2)

        # 2. Oversized cat (>20% area, B3 close-up person risk -> never suppress person)
        big_cat = [
            {"label": "cat", "confidence": 0.85, "box_xyxy": [100, 50, 600, 550]},
            {"label": "person", "confidence": 0.50, "box_xyxy": [105, 55, 595, 545]},
        ]
        self.assertEqual(len(suppress_pet_person_overlap(big_cat, 800, 600)), 2)

        # 3. Margin < 0.15 -> keep both
        close_margin = [
            {"label": "cat", "confidence": 0.62, "box_xyxy": [100, 200, 300, 400]},
            {"label": "person", "confidence": 0.52, "box_xyxy": [102, 202, 298, 398]},
        ]
        self.assertEqual(len(suppress_pet_person_overlap(close_margin, 800, 600)), 2)

    def test_untracked_one_frame_person_glitches_retry_instead_of_immediate_siren(self):
        # Two disconnected 1-frame person glitches: no track reaches min_hits=2
        glitch_scene = {
            "camera_id": "cam01",
            "event_id": "glitch1",
            "decision": "person",
            "confirmed_labels": ["person"],
            "frame_hits": {"person": 2, "dog": 0, "cat": 0},
            "settings": {"min_hits": 2},
            "complete": True,
            "frames": [
                {"index": 1, "file": "01.jpg", "status": "ok", "width": 800, "height": 600,
                 "detections": [{"label": "person", "confidence": 0.48, "box_xyxy": [10, 10, 120, 220]}]},
                {"index": 2, "file": "02.jpg", "status": "ok", "width": 800, "height": 600, "detections": []},
                {"index": 3, "file": "03.jpg", "status": "ok", "width": 800, "height": 600, "detections": []},
                {"index": 4, "file": "04.jpg", "status": "ok", "width": 800, "height": 600, "detections": []},
                {"index": 5, "file": "05.jpg", "status": "ok", "width": 800, "height": 600,
                 "detections": [{"label": "person", "confidence": 0.47, "box_xyxy": [650, 300, 780, 560]}]},
            ],
            "watch": {
                "alarm": False, "reasons": [], "evidence_index": None,
                "tracks": [
                    {"id": 1, "frames": [1], "identity": "uncertain", "name": None},
                    {"id": 2, "frames": [5], "identity": "uncertain", "name": None},
                ],
            },
        }
        self.assertIsNone(candidate(glitch_scene))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            captures = root / "captures"
            captures.mkdir()
            store = Store(root / "state", captures, ("telegram",))
            clock = Clock()
            with patch("actions.time", clock), patch("guard.time", clock):
                store.begin_upload(captures / "cam01" / "glitch1", "pir")
                store.publish(glitch_scene, True)
                light, siren, ticket, *_ = store.outputs("cam01")
                self.assertEqual((light, siren), (0, 0))
                self.assertNotEqual(ticket, "-")
                row = next(r for r in store.recent() if r["event"] == "glitch1")
                self.assertEqual(row["stage"], "check")

                # Retry shows a normal small cat -> clears cleanly, no siren, no notice
                pet_retry = {
                    "camera_id": "cam01", "event_id": ticket, "decision": "pet_only",
                    "confirmed_labels": ["cat"], "frame_hits": {"person": 0, "dog": 0, "cat": 5},
                    "settings": {"min_hits": 2}, "complete": True,
                    "frames": [
                        {"index": i, "file": f"{i:02d}.jpg", "status": "ok", "width": 800, "height": 600,
                         "detections": [{"label": "cat", "confidence": 0.72, "box_xyxy": [100, 200, 260, 360]}]}
                        for i in range(1, 6)
                    ],
                    "watch": {"alarm": False, "reasons": [], "evidence_index": None, "tracks": []},
                }
                store.begin_upload(captures / "cam01" / ticket, "retry")
                store.publish(pet_retry, True)
                row = next(r for r in store.recent() if r["event"] == "glitch1")
                self.assertEqual(row["stage"], "cleared")
                clock.now += 25
                self.assertEqual(store.outputs("cam01")[:2], (0, 0))
                with store.db() as db:
                    jobs = db.execute("SELECT kind, payload FROM deliveries WHERE event='glitch1' AND kind!='observation'").fetchall()
                self.assertEqual(jobs, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
