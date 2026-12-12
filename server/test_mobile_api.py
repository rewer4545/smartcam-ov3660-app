"""Tests for LAN/4G mobile API (/mobile/*) used by SmartCamOV3660.apk without Tailscale."""
import base64
import json
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote

import cv2
import numpy as np

from actions import Store
from server import CameraHandler


def sample_jpeg(seed):
    rng = np.random.default_rng(seed)
    img = rng.integers(30, 225, (200, 200, 3), dtype=np.uint8)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 90])
    assert ok
    return buf.tobytes()


class FakeFace:
    def __init__(self, responses):
        self._responses = list(responses)

    def observe(self, image, *, calibrate=False):
        return self._responses.pop(0) if self._responses else []


class MobileApiTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        output = root / "captures"
        output.mkdir()
        self.store = Store(root / "state", output)
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), CameraHandler)
        self.http.output = output
        self.http.control = self.store
        self.http.session = "pc-console-session"
        self.http.mobile_session = "mobile-app-session"
        self.http.token = b"mobile-test-token-2026"
        self.http.enroll_faces = None
        worker = threading.Thread(target=self.http.serve_forever, kwargs={"poll_interval": 0.04})
        worker.start()
        self.addCleanup(self.http.server_close)
        self.addCleanup(worker.join)
        self.addCleanup(self.http.shutdown)

    def req(self, method, path, body=None, headers=None):
        conn = HTTPConnection("127.0.0.1", self.http.server_port, timeout=5)
        hdrs = dict(headers or {})
        raw = None
        if body is not None:
            raw = json.dumps(body).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        try:
            conn.request(method, path, body=raw, headers=hdrs)
            resp = conn.getresponse()
            data = resp.read()
            ctype = resp.getheader("Content-Type", "")
            parsed = json.loads(data) if "json" in ctype else data
            return resp.status, parsed, resp
        finally:
            conn.close()

    def test_mobile_static_assets_accept_lan_and_tunnel_host_headers(self):
        # Unlike /console/* (loopback-only), /mobile serves to LAN IPs and Cloudflare Tunnel hosts.
        for host in ("192.168.1.25:8000", "demo.trycloudflare.com"):
            status, html, _ = self.req("GET", "/mobile", headers={"Host": host})
            self.assertEqual(status, 200)
            self.assertIn(b"Smart Cam OV3660", html)
            self.assertEqual(self.req("GET", "/mobile/app.js", headers={"Host": host})[0], 200)
            self.assertEqual(self.req("GET", "/mobile/app.css", headers={"Host": host})[0], 200)
            self.assertEqual(self.req("GET", "/mobile/manifest.json", headers={"Host": host})[0], 200)

    def test_mobile_login_cookie_modes_zone_and_logout(self):
        self.assertEqual(self.req("GET", "/mobile/state?camera=cam01")[0], 401)
        self.assertEqual(self.req("POST", "/mobile/login", {"token": "wrong"})[0], 401)

        status, data, resp = self.req("POST", "/mobile/login", {"token": "mobile-test-token-2026"})
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        set_cookie = resp.getheader("Set-Cookie", "")
        self.assertIn("mob_session=mobile-app-session", set_cookie)
        self.assertIn("HttpOnly", set_cookie)

        cookie = {"Cookie": "mob_session=mobile-app-session", "Host": "192.168.1.25:8000"}
        # Cross-origin POST with cookie is blocked.
        self.assertEqual(
            self.req("POST", "/mobile/silence", {"camera": "cam01"}, headers={**cookie, "Origin": "https://evil.example"})[0],
            403,
        )

        # State, mode switch, silence, test siren, and zone versioning work cleanly.
        status, state, _ = self.req("GET", "/mobile/state?camera=cam01", headers=cookie)
        self.assertEqual(status, 200)
        self.assertEqual(state["people_count"], 0)

        status, res, _ = self.req("POST", "/mobile/mode", {"camera": "cam01", "mode": "home"}, headers=cookie)
        self.assertEqual(status, 200)
        self.assertEqual(res["mode"], "home")

        self.assertEqual(self.req("POST", "/mobile/test", {"camera": "cam01"}, headers=cookie)[0], 200)
        self.assertEqual(self.req("POST", "/mobile/silence", {"camera": "cam01"}, headers=cookie)[0], 200)

        status, z1, _ = self.req("POST", "/mobile/zone", {"camera": "cam01", "rect": [0.1, 0.2, 0.8, 0.9], "version": 0}, headers=cookie)
        self.assertEqual(status, 200)
        self.assertEqual(z1["zone"]["version"], 1)
        # Stale version gets 409 Conflict.
        self.assertEqual(
            self.req("POST", "/mobile/zone", {"camera": "cam01", "rect": None, "version": 0}, headers=cookie)[0],
            409,
        )

        # Logout clears session cookie.
        status, _, resp = self.req("POST", "/mobile/logout", headers=cookie)
        self.assertEqual(status, 200)
        self.assertIn("Max-Age=0", resp.getheader("Set-Cookie", ""))

    def test_mobile_bearer_token_and_faces_lifecycle(self):
        auth = {"Authorization": "Bearer mobile-test-token-2026"}
        v = np.eye(1, 128, 7, dtype=np.float32).ravel()
        obs = [{"box": [25, 25, 145, 145], "reason": "clear", "vector": v}]
        self.http.enroll_faces = FakeFace([obs, obs])
        imgs = [
            "data:image/jpeg;base64," + base64.b64encode(sample_jpeg(101)).decode("ascii"),
            "data:image/jpeg;base64," + base64.b64encode(sample_jpeg(102)).decode("ascii"),
        ]
        status, data, _ = self.req("POST", "/mobile/faces", {"name": "Bố", "images": imgs}, headers=auth)
        self.assertEqual(status, 200, data)
        self.assertEqual(data["person"]["name"], "Bố")

        status, raw, _ = self.req("GET", "/mobile/faces/avatar?name=" + quote("Bố"), headers=auth)
        self.assertEqual(status, 200)
        self.assertTrue(raw.startswith(b"\xff\xd8\xff"))

        status, data, _ = self.req("POST", "/mobile/faces/delete", {"name": "Bố"}, headers=auth)
        self.assertEqual(status, 200)
        self.assertEqual(data["people"], [])

    def test_tai_app_download_page_qr_and_apk(self):
        # /tai-app is a public client-installer helper (no auth needed, serves only static APK & QR).
        status, html_bytes, _ = self.req("GET", "/tai-app", headers={"Host": "192.168.1.25:8000"})
        self.assertEqual(status, 200)
        self.assertIn(b"SmartCamOV3660.apk", html_bytes)
        self.assertIn(b"192.168.1.25:8000", html_bytes)

        status, svg_bytes, resp = self.req("GET", "/tai-app/qr.svg", headers={"Host": "192.168.1.25:8000"})
        self.assertEqual(status, 200)
        self.assertIn("image/svg+xml", resp.getheader("Content-Type", ""))
        self.assertIn(b"<svg", svg_bytes)

        # Verify QR PNG decodes cleanly via OpenCV QRCodeDetector.
        from qr_svg import qr_png_bytes
        url = "http://192.168.1.25:8000/tai-app/SmartCamOV3660.apk"
        png = qr_png_bytes(url, scale=8)
        img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_GRAYSCALE)
        decoded, _, _ = cv2.QRCodeDetector().detectAndDecode(img)
        self.assertEqual(decoded, url)

        status, apk_bytes, resp = self.req("GET", "/tai-app/SmartCamOV3660.apk", headers={"Host": "192.168.1.25:8000"})
        self.assertEqual(status, 200)
        self.assertTrue(apk_bytes.startswith(b"PK\x03\x04"))
        self.assertIn("android.package-archive", resp.getheader("Content-Type", ""))


if __name__ == "__main__":
    unittest.main()
