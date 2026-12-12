"""Keep ordinary SD replay unchanged and exclude desktop pixels from screen-recorded tests."""
import unittest

import numpy as np

from faces import decode
from thu_video import camera_region, crop_camera, encode_frame


class ReplayRegionTest(unittest.TestCase):
    def test_recording_needs_explicit_sd_crop(self):
        with self.assertRaises(ValueError):
            camera_region(1280, 720, None)
        with self.assertRaises(ValueError):
            camera_region(1280, 720, (20, 10, 800, 600))
        with self.assertRaises(ValueError):
            camera_region(1280, 720, (1050, 685, 480, 320))
        with self.assertRaises(ValueError):
            camera_region(1280, 720, (374, 159, 480, 320), [(478, 300, 10, 10)])

    def test_mask_is_relative_to_crop_and_preserves_source(self):
        screen = np.full((720, 1280, 3), 230, np.uint8)
        screen[159:479, 374:854] = 53
        region = camera_region(1280, 720, (374, 159, 480, 320), [(402, 0, 78, 26)])
        photo = crop_camera(screen, region)
        self.assertEqual(photo.shape, (320, 480, 3))
        self.assertTrue(np.all(photo[:26, 402:] == 114))
        self.assertTrue(np.all(photo[26:] == 53))
        self.assertTrue(np.all(screen[159:479, 374:854] == 53))
        native = decode(encode_frame(photo, "hien-thi"))
        self.assertEqual(native.shape, photo.shape)
        self.assertLess(abs(int(native[100, 200, 1]) - 53), 3)

    def test_sd_replay_keeps_padding_and_resolution(self):
        photo = np.full((320, 480, 3), 50, np.uint8)
        self.assertTrue(np.array_equal(crop_camera(photo, camera_region(480, 320, None)), photo))
        for mode, w, h in (("thap", 320, 240), ("360p", 640, 360), ("trung-binh", 640, 480)):
            with self.subTest(mode=mode):
                encoded = decode(encode_frame(photo, mode))
                self.assertEqual(encoded.shape, (h, w, 3))
                self.assertLess(abs(int(encoded[0, 0, 0]) - 114), 5)
                self.assertLess(abs(int(encoded[h // 2, w // 2, 0]) - 50), 4)

