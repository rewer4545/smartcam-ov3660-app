"""Tests for familiar-face enrollment, listing, avatar, and deletion APIs (PC & Mobile bridge)."""
import base64
import json
import os
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote

import cv2
import numpy as np

from actions import Store
from faces import KNOWN, MIN_DETAIL, MIN_FACE, UNKNOWN, read_gallery
from server import CameraHandler


def make_jpeg(seed, size=(240, 240)):
    rng = np.random.default_rng(seed)
    img = rng.integers(30, 225, (size[1], size[0], 3), dtype=np.uint8)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 90])
    assert ok
    return buf.tobytes()


def b64_jpeg(raw, prefix=True):
    txt = base64.b64encode(raw).decode("ascii")
    return f"data:image/jpeg;base64,{txt}" if prefix else txt


class FakeFaceEngine:
    """Deterministic face observer returning configurable observations per call."""
    def __init__(self, responses):
        self._responses = list(responses)

    def observe(self, image, *, calibrate=False):
        if not self._responses:
            return []
        return self._responses.pop(0)


class FacesApiTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        output = root / "captures"
        output.mkdir()
        self.state = root / "state"
        self.store = Store(self.state, output)
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), CameraHandler)
        self.http.output = output
        self.http.control = self.store
        self.http.session = "console-test-session"
        self.http.token = b"camera-local-tests"
        self.http.enroll_faces = None
        worker = threading.Thread(target=self.http.serve_forever, kwargs={"poll_interval": 0.04})
        worker.start()
        self.addCleanup(self.http.server_close)
        self.addCleanup(worker.join)
        self.addCleanup(self.http.shutdown)

    def req(self, method, path, body=None, headers=None):
        conn = HTTPConnection("127.0.0.1", self.http.server_port, timeout=5)
        hdrs = dict(headers or {})
        payload = None
        if body is not None:
            payload = json.dumps(body).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        try:
            conn.request(method, path, body=payload, headers=hdrs)
            resp = conn.getresponse()
            raw = resp.read()
            ctype = resp.getheader("Content-Type", "")
            data = json.loads(raw) if "json" in ctype else raw
            return resp.status, data, resp
        finally:
            conn.close()

    def test_security_constants_remain_unchanged(self):
        self.assertEqual(MIN_FACE, 56)
        self.assertEqual(MIN_DETAIL, 35.0)
        self.assertEqual(KNOWN, 0.45)
        self.assertEqual(UNKNOWN, 0.25)

    def test_console_faces_auth_and_full_lifecycle(self):
        # Unauthenticated requests are rejected.
        self.assertEqual(self.req("GET", "/console/faces")[0], 401)
        self.assertEqual(self.req("POST", "/console/faces", {"name": "An", "images": []})[0], 401)
        self.assertEqual(self.req("GET", "/console/faces", headers={"Host": "evil.local"})[0], 403)

        cookie = {"Cookie": "cam_session=console-test-session"}
        status, data, _ = self.req("GET", "/console/faces", headers=cookie)
        self.assertEqual(status, 200)
        self.assertEqual(data["people"], [])

        # Enroll a Vietnamese name with 2 clear matching photos.
        v = np.eye(1, 128, 3, dtype=np.float32).ravel()
        obs = [{"box": [40, 40, 160, 160], "reason": "clear", "vector": v}]
        self.http.enroll_faces = FakeFaceEngine([obs, obs])
        img1, img2 = make_jpeg(11), make_jpeg(22)
        status, data, _ = self.req(
            "POST",
            "/console/faces",
            {"name": "Nguyễn An", "images": [b64_jpeg(img1), b64_jpeg(img2)]},
            headers=cookie,
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        self.assertEqual(data["person"]["name"], "Nguyễn An")
        self.assertEqual(data["person"]["samples"], 2)
        self.assertTrue(data["person"]["avatar"])

        # Gallery on disk immediately reflects enrollment for Watch.snapshot().
        gallery, _ = read_gallery(self.state)
        self.assertIn("Nguyễn An", gallery)
        self.assertEqual(len(gallery["Nguyễn An"]), 2)

        # /console/events reports people_count = 1.
        status, ev, _ = self.req("GET", "/console/events", headers=cookie)
        self.assertEqual(status, 200)
        self.assertEqual(ev["people_count"], 1)

        # Avatar JPEG is served cleanly.
        status, raw, resp = self.req(
            "GET",
            "/console/faces/avatar?name=" + quote("Nguyễn An"),
            headers=cookie,
        )
        self.assertEqual(status, 200)
        self.assertTrue(raw.startswith(b"\xff\xd8\xff"))
        self.assertEqual(resp.getheader("Content-Type"), "image/jpeg")

        # Delete removes both gallery entry and avatar.
        status, data, _ = self.req("POST", "/console/faces/delete", {"name": "Nguyễn An"}, headers=cookie)
        self.assertEqual(status, 200)
        self.assertEqual(data["people"], [])
        gallery, _ = read_gallery(self.state)
        self.assertEqual(gallery, {})
        self.assertEqual(self.req("GET", "/console/faces/avatar?name=" + quote("Nguyễn An"), headers=cookie)[0], 404)

    def test_enrollment_validation_reports_exact_bad_photo(self):
        cookie = {"Cookie": "cam_session=console-test-session"}
        v1 = np.eye(1, 128, 0, dtype=np.float32).ravel()
        v2 = np.eye(1, 128, 1, dtype=np.float32).ravel()

        # Too few images.
        status, data, _ = self.req("POST", "/console/faces", {"name": "An", "images": [b64_jpeg(make_jpeg(1))]}, headers=cookie)
        self.assertEqual(status, 400)
        self.assertEqual(data["error"], "invalid_count")

        # Duplicate image pixels.
        same = make_jpeg(7)
        self.http.enroll_faces = FakeFaceEngine([[{"box": [20, 20, 120, 120], "reason": "clear", "vector": v1}]])
        status, data, _ = self.req("POST", "/console/faces", {"name": "An", "images": [b64_jpeg(same), b64_jpeg(same)]}, headers=cookie)
        self.assertEqual(status, 400)
        self.assertEqual(data["error"], "duplicate")
        self.assertEqual(data["photo_index"], 2)

        # Blurry photo #2 reports exact index and Vietnamese reason.
        self.http.enroll_faces = FakeFaceEngine([
            [{"box": [20, 20, 120, 120], "reason": "clear", "vector": v1}],
            [{"box": [20, 20, 120, 120], "reason": "blur_or_low_contrast"}],
        ])
        status, data, _ = self.req(
            "POST",
            "/console/faces",
            {"name": "An", "images": [b64_jpeg(make_jpeg(3)), b64_jpeg(make_jpeg(4))]},
            headers=cookie,
        )
        self.assertEqual(status, 400)
        self.assertEqual(data["error"], "blur_or_low_contrast")
        self.assertEqual(data["photo_index"], 2)
        self.assertIn("mờ", data["detail"])

        # Mismatched person in photo #2.
        self.http.enroll_faces = FakeFaceEngine([
            [{"box": [20, 20, 120, 120], "reason": "clear", "vector": v1}],
            [{"box": [20, 20, 120, 120], "reason": "clear", "vector": v2}],
        ])
        status, data, _ = self.req(
            "POST",
            "/console/faces",
            {"name": "An", "images": [b64_jpeg(make_jpeg(5)), b64_jpeg(make_jpeg(6))]},
            headers=cookie,
        )
        self.assertEqual(status, 400)
        self.assertEqual(data["error"], "mismatch")
        self.assertEqual(data["photo_index"], 2)

    def test_phone_bridge_faces_api_and_csp(self):
        # Verify updated PC UI serves cleanly with blob:/data: preview support in CSP.
        status, html, resp = self.req("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"panel-faces", html)
        self.assertIn("blob:", resp.getheader("Content-Security-Policy", ""))

        # Bridge requires valid X-Node-Key.
        with patch.dict(os.environ, {"NODE_RED_KEY": "secret-bridge-key-123456"}):
            self.assertEqual(self.req("GET", "/bridge/faces?camera=cam01")[0], 403)
            hdrs = {"X-Node-Key": "secret-bridge-key-123456"}
            v = np.eye(1, 128, 5, dtype=np.float32).ravel()
            obs = [{"box": [30, 30, 150, 150], "reason": "clear", "vector": v}]
            self.http.enroll_faces = FakeFaceEngine([obs, obs])
            status, data, _ = self.req(
                "POST",
                "/bridge/faces?camera=cam01",
                {"name": "Mẹ", "images": [b64_jpeg(make_jpeg(31)), b64_jpeg(make_jpeg(32))]},
                headers=hdrs,
            )
            self.assertEqual(status, 200, data)
            self.assertEqual(data["people"][0]["name"], "Mẹ")

            status, raw, _ = self.req("GET", "/bridge/faces/avatar?camera=cam01&name=" + quote("Mẹ"), headers=hdrs)
            self.assertEqual(status, 200)
            self.assertTrue(raw.startswith(b"\xff\xd8\xff"))

            status, data, _ = self.req("POST", "/bridge/faces/delete?camera=cam01", {"name": "Mẹ"}, headers=hdrs)
            self.assertEqual(status, 200)
            self.assertEqual(data["people"], [])

    def test_face_precheck_endpoint_pc_and_mobile(self):
        cookie = {"Cookie": "cam_session=" + self.http.session}
        mob = {"X-Camera-Token": self.http.token.decode("ascii")}
        v = np.eye(1, 128, 3, dtype=np.float32).ravel()

        # Too-small face returns ok=False with actionable Vietnamese guidance
        self.http.enroll_faces = FakeFaceEngine([
            [{"box": [10, 10, 58, 70], "reason": "small_or_clipped", "width_px": 48, "height_px": 60, "aligned_detail": 5.0}]
        ])
        st, data, _ = self.req("POST", "/console/faces/check", {"image": b64_jpeg(make_jpeg(41))}, headers=cookie)
        self.assertEqual(st, 200)
        self.assertFalse(data["ok"])
        self.assertEqual(data["reason"], "small_or_clipped")
        self.assertIn("40–70 cm", data["detail"])

        # Clear face returns ok=True on mobile endpoint too
        self.http.enroll_faces = FakeFaceEngine([
            [{"box": [20, 20, 220, 240], "reason": "clear", "width_px": 200, "height_px": 220, "aligned_detail": 180.0, "vector": v}]
        ])
        st, data, _ = self.req("POST", "/mobile/faces/check", {"image": b64_jpeg(make_jpeg(42))}, headers=mob)
        self.assertEqual(st, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["reason"], "clear")


if __name__ == "__main__":
    unittest.main()
