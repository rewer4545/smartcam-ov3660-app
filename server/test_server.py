"""Exercise the P1 upload API over localhost without an ESP32."""

import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path

from server import CameraHandler

TOKEN = "p1-local-test-token"
JPEG = Path(__file__).with_name("test_frame.jpg").read_bytes()


class UploadTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.output = Path(directory.name)
        server = ThreadingHTTPServer(("127.0.0.1", 0), CameraHandler)
        server.token = TOKEN.encode("ascii")
        server.output = self.output
        self.port = server.server_port
        worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(worker.join)
        self.addCleanup(server.shutdown)

    def request(self, method, path, body=None, headers=None):
        connection = HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            connection.request(method, path, body=body, headers=headers or {})
            response = connection.getresponse()
            response.read()
            return response.status
        finally:
            connection.close()

    def upload(self, index="1", body=JPEG, **overrides):
        headers = {
            "Content-Type": "image/jpeg",
            "X-Camera-Token": TOKEN,
            "X-Camera-Id": "cam01",
            "X-Event-Id": "event_test",
            "X-Frame-Index": str(index),
        }
        headers.update(overrides)
        return self.request("POST", "/api/frames", body, headers)

    def test_health_and_five_frame_burst(self):
        self.assertEqual(self.request("GET", "/health"), 200)
        for index in range(1, 6):
            self.assertEqual(self.upload(index), 201)
        files = sorted((self.output / "cam01" / "event_test").iterdir())
        self.assertEqual([file.name for file in files], ["01.jpg", "02.jpg", "03.jpg", "04.jpg", "05.jpg"])
        self.assertTrue(all(file.read_bytes() == JPEG for file in files))

    def test_concurrent_retry_and_conflicting_frame(self):
        with ThreadPoolExecutor(max_workers=2) as workers:
            responses = [workers.submit(self.upload) for _ in range(2)]
            self.assertEqual(sorted(response.result() for response in responses), [200, 201])
        # Insert a valid JPEG comment after the start-of-image marker.
        different_image = JPEG[:2] + b"\xff\xfe\x00\x03!" + JPEG[2:]
        self.assertEqual(self.upload(body=different_image), 409)
        self.assertEqual((self.output / "cam01" / "event_test" / "01.jpg").read_bytes(), JPEG)

    def test_invalid_uploads_leave_no_files(self):
        self.assertEqual(self.upload(**{"X-Camera-Token": "wrong"}), 401)
        self.assertEqual(self.upload(**{"Content-Type": "text/plain"}), 415)
        self.assertEqual(self.upload(**{"X-Event-Id": "../test"}), 400)
        self.assertEqual(self.upload(**{"X-Camera-Id": "CON"}), 400)
        self.assertEqual(self.upload(index=0), 400)
        self.assertEqual(self.upload(body=JPEG[:-2]), 400)
        self.assertEqual(self.upload(body=b"short", **{"Content-Length": str(1024 * 1024 + 1)}), 413)
        self.assertEqual(list(self.output.iterdir()), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
