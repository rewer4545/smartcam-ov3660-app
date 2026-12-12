import unittest
from unittest.mock import Mock

from watch import Watch


class CorroboratedPersonTest(unittest.TestCase):
    def run_burst(self, hashes, face_boxes, bodies, reason="blur_or_low_contrast"):
        watch = Watch.__new__(Watch)
        watch.faces = Mock()
        watch.faces.observe.side_effect = [
            [{"box": box, "reason": reason, "confidence": .98}] if box else [] for box in face_boxes
        ]
        frames = [{"file": str(i), "detections": []} for i in range(len(hashes))]
        images = {f["file"]: b"" for f in frames}
        digests = dict(zip(images, hashes))
        def compact(name):
            b = bodies[int(name)]
            return {"detections": [{"box_xyxy": b, "label": "person", "confidence": .75}]}, 3
        watch.confirm_close_people(frames, images, digests, 2, compact, {})
        return [f["detections"] for f in frames]

    def test_two_independent_detectors_and_frames_may_restore_body_box(self):
        body = [10, 5, 220, 300]
        face = [65, 15, 155, 130]
        rows = self.run_burst(["a", "b"], [face, face], [body, body])
        self.assertEqual([r[0]["view"] for r in rows], ["compact_face", "compact_face"])
        self.assertEqual(rows[0][0]["box_xyxy"], body)
        self.assertNotIn("face", rows[0][0])

    def test_duplicate_jpegs_or_wrong_face_location_do_not_confirm(self):
        body = [20, 0, 220, 300]
        face = [70, 30, 160, 115]
        for hashes, faces in ((["a", "a"], [face, face]),
                              (["a", "b"], [face, [240, 25, 310, 100]]),
                              (["a", "b"], [None, face])):
            self.assertEqual(self.run_burst(hashes, faces, [body, body]), [[], []])

    def test_faces_with_uncertain_pose_or_different_locations_do_not_confirm(self):
        body = [0, 0, 360, 400]
        left = [24, 30, 90, 100]
        right = [225, 45, 302, 125]
        self.assertEqual(self.run_burst(["a", "b"], [left, right], [body, body]), [[], []])
        self.assertEqual(self.run_burst(["a", "b"], [left, left], [body, body],
                                       "pose_or_occlusion"), [[], []])

