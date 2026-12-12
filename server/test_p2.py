"""Regression tests for distinct-frame votes, interrupted bursts and the bundled model."""
import tempfile
import unittest
from pathlib import Path

from p2 import Analyzer, decide


def make_frames(labels):
    return [{"index": i, "status": "ok", "detections": [{"label": value} for value in frame]}
            for i, frame in enumerate(labels, 1)]


class VoteTest(unittest.TestCase):
    def outcome(self, labels):
        return decide(make_frames(labels), expected=5, min_hits=2)

    def test_two_boxes_in_one_frame(self):
        result = self.outcome([["person", "person"], [], [], [], []])
        self.assertEqual(result["frame_hits"]["person"], 1)
        self.assertEqual(result["decision"], "uncertain")

    def test_mixed_people_and_pets_with_gap(self):
        result = self.outcome([["person", "dog"], [], ["dog"], ["person"], []])
        self.assertEqual(result["decision"], "person")
        self.assertEqual(set(result["confirmed_labels"]), {"person", "dog"})

    def test_one_person_vote_prevents_pet_only(self):
        self.assertEqual(self.outcome([["cat"], ["cat"], [], ["person"], []])["decision"], "uncertain")

    def test_missing_and_unreadable_frames(self):
        one = self.outcome([["cat"], ["cat"]])
        self.assertEqual(one["decision"], "uncertain")
        self.assertEqual(one["missing_indices"], [3, 4, 5])
        frames = make_frames([[], [], [], []]) + [{"index": 5, "status": "unreadable"}]
        self.assertEqual(decide(frames, 5, 2)["decision"], "uncertain")
        self.assertEqual(self.outcome([["person"], ["person"]])["decision"], "person")


class ModelTest(unittest.TestCase):
    def test_secondary_view_needs_primary_evidence_for_that_class(self):
        class ProbeModel:
            name=sha256="fixture"
            def detect(self,data):
                detections=[{"label":"person"}] if data==b"first human" else []
                return {"width":200,"height":120,"detections":detections}
            def detect_compact(self,data):
                labels=["dog","person"] if data==b"other frame" else ["dog"]
                return {"width":200,"height":120,"detections":[{"label":v} for v in labels]}
        from unittest.mock import patch
        model=Analyzer(ProbeModel(),expected=2,min_hits=2,confidence=.45)
        with tempfile.TemporaryDirectory() as root, patch("p2.render",return_value="<html></html>"):
            event=Path(root)/"cam01"/"trial";event.mkdir(parents=True)
            (event/"01.jpg").write_bytes(b"no initial hit")
            (event/"02.jpg").write_bytes(b"other frame")
            self.assertEqual(model.analyze(event)["decision"],"no_target")
            (event/"01.jpg").write_bytes(b"first human")
            result=model.analyze(event)
            self.assertEqual(result["frame_hits"],{"person":2,"cat":0,"dog":0})
            self.assertEqual(result["decision"],"person")

    def test_real_model_and_updated_images(self):
        from detector import Detector
        model = Analyzer(Detector(0.45), expected=2, min_hits=2, confidence=0.45)
        good = Path(__file__).with_name("test_frame.jpg").read_bytes()
        with tempfile.TemporaryDirectory() as root:
            event = Path(root) / "cam01" / "test"
            event.mkdir(parents=True)
            (event / "01.jpg").write_bytes(good)
            (event / "02.jpg").write_bytes(b"not a JPEG")
            self.assertEqual(model.analyze(event)["unreadable_indices"], [2])
            (event / "02.jpg").write_bytes(good)
            self.assertEqual(model.analyze(event)["decision"], "no_target")
            self.assertIsNone(model.analyze(event))
            self.assertTrue((event / "ket_qua.html").is_file())


if __name__ == "__main__":
    unittest.main(verbosity=2)
