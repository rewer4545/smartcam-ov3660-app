"""Tests for B3: oversized pet boxes (>20% of frame) are treated as unclear in away and night."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from actions import Store
from guard import MAX_PET_AREA, oversized_pet


class Clock:
    def __init__(self):
        self.now = time.time()

    def time(self):
        return self.now


def make_pet_result(event, label, box, width=800, height=600):
    frames = [
        {
            "index": i,
            "file": f"{i:02d}.jpg",
            "status": "ok",
            "width": width,
            "height": height,
            "detections": [{"label": label, "confidence": 0.65, "box_xyxy": list(box)}],
        }
        for i in range(1, 6)
    ]
    return {
        "camera_id": "cam01",
        "event_id": event,
        "decision": "pet_only",
        "confirmed_labels": [label],
        "frame_hits": {"person": 0, "cat": 5 if label == "cat" else 0, "dog": 5 if label == "dog" else 0},
        "complete": True,
        "frames": frames,
        "watch": {"alarm": False, "reasons": [], "tracks": [], "evidence_index": None},
    }


class LargePetRuleTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.captures = root / "captures"
        self.captures.mkdir()
        self.store = Store(root / "state", self.captures, ("telegram",))
        self.clock = Clock()
        for mod in ("actions.time", "guard.time"):
            ctx = patch(mod, self.clock)
            ctx.start()
            self.addCleanup(ctx.stop)

    def publish_pir(self, event, result, source="pir"):
        self.store.begin_upload(self.captures / "cam01" / event, source)
        self.store.publish(result, True)

    def test_oversized_pet_boundary(self):
        # 800x600 = 480,000 px -> 20% = 96,000 px (e.g., 300x320 = 96,000 exactly, 301x320 > 20%).
        self.assertEqual(MAX_PET_AREA, 0.20)
        self.assertFalse(oversized_pet(make_pet_result("e_eq", "cat", [0, 0, 300, 320])))
        self.assertTrue(oversized_pet(make_pet_result("e_gt", "cat", [0, 0, 301, 320])))
        self.assertTrue(oversized_pet(make_pet_result("e_dog", "dog", [100, 100, 500, 500])))

    def test_large_pet_becomes_unclear_in_away_and_night_without_siren(self):
        for mode in ("away", "night"):
            with self.subTest(mode=mode):
                self.store.silence("cam01")
                self.store.operator("cam01", "arm_mode", mode)
                self.clock.now += 65
                ev = f"big_cat_{mode}"
                # 500x300 = 150,000 / 480,000 = 31.25% > 20%
                self.publish_pir(ev, make_pet_result(ev, "cat", [100, 100, 600, 400]))
                light, siren, ticket, *_ = self.store.outputs("cam01")
                self.assertEqual((light, siren), (0, 0))
                self.assertNotEqual(ticket, "-")
                row = next(r for r in self.store.recent() if r["event"] == ev)
                self.assertEqual((row["stage"], row["reason"]), ("check", "unclassified_pir"))

                # Retry also returns oversized cat -> unclassified notice (alarm=False), no siren.
                self.publish_pir(ticket, make_pet_result(ticket, "cat", [100, 100, 600, 400]), "retry")
                row = next(r for r in self.store.recent() if r["event"] == ev)
                self.assertEqual((row["stage"], row["reason"]), ("unclassified", "unclassified_pir"))
                with self.store.db() as db:
                    jobs = db.execute("SELECT kind, payload FROM deliveries WHERE event=?", (ev,)).fetchall()
                self.assertEqual([(j["kind"], json.loads(j["payload"])["alarm"]) for j in jobs],
                                 [("unclear_motion", False)])
                self.clock.now += 25
                self.assertEqual(self.store.outputs("cam01")[:2], (0, 0))

    def test_small_dog_still_clears_as_pet_only(self):
        for mode in ("away", "night"):
            with self.subTest(mode=mode):
                self.store.silence("cam01")
                self.store.operator("cam01", "arm_mode", mode)
                self.clock.now += 65
                ev = f"small_dog_{mode}"
                # 200x200 = 40,000 / 480,000 = 8.33% <= 20%
                self.publish_pir(ev, make_pet_result(ev, "dog", [100, 200, 300, 400]))
                light, siren, ticket, *_ = self.store.outputs("cam01")
                self.assertEqual((light, siren), (0, 0))
                self.assertNotEqual(ticket, "-")
                row = next(r for r in self.store.recent() if r["event"] == ev)
                self.assertEqual((row["stage"], row["reason"]), ("check", "verify_pet"))

                self.publish_pir(ticket, make_pet_result(ticket, "dog", [100, 200, 300, 400]), "retry")
                row = next(r for r in self.store.recent() if r["event"] == ev)
                self.assertEqual(row["stage"], "cleared")
                with self.store.db() as db:
                    jobs = db.execute("SELECT kind FROM deliveries WHERE event=?", (ev,)).fetchall()
                self.assertEqual(jobs, [])
                self.assertEqual(self.store.outputs("cam01")[:2], (0, 0))

    def test_large_pet_ignored_in_home_and_disarmed(self):
        for mode in ("home", "disarmed"):
            with self.subTest(mode=mode):
                self.store.silence("cam01")
                self.store.operator("cam01", "arm_mode", mode)
                self.clock.now += 65
                ev = f"big_cat_{mode}"
                self.publish_pir(ev, make_pet_result(ev, "cat", [100, 100, 600, 400]))
                self.assertEqual(self.store.outputs("cam01")[:3], (0, 0, "-"))
                with self.store.db() as db:
                    jobs = db.execute("SELECT kind FROM deliveries WHERE event=?", (ev,)).fetchall()
                self.assertEqual(jobs, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
