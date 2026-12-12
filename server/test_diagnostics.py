"""Checks the read-only local PC status against actual uploads and runtime objects."""
import json
import tempfile
import threading
import time
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

from actions import Store
from diagnostics import observations
from server import CameraHandler
from uploads import save_frame

JPEG = Path(__file__).with_name("test_frame.jpg").read_bytes()


class PcStatus(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        output = root / "captures"
        output.mkdir()
        self.store = Store(root/"state", output)
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), CameraHandler)
        self.http.output = output
        self.http.control = self.store
        self.http.session = "local-test"
        self.http.token = b"camera-local-tests"
        worker = threading.Thread(target=self.http.serve_forever, kwargs={"poll_interval": .04})
        worker.start()
        self.addCleanup(self.http.server_close)
        self.addCleanup(worker.join)
        self.addCleanup(self.http.shutdown)

    def request(self, method, endpoint, headers=None):
        conn = HTTPConnection("127.0.0.1", self.http.server_port, timeout=3)
        try:
            conn.request(method, endpoint, headers=headers or {})
            r = conn.getresponse()
            return r.status, json.loads(r.read())
        finally:
            conn.close()

    def test_requires_the_local_console_session(self):
        endpoint = "/console/system?camera=cam01"
        self.assertEqual(self.request("GET", endpoint)[0], 401)
        self.assertEqual(self.request("GET", endpoint, {"Host":"camera-lan"})[0], 403)
        headers = {"Cookie":"cam_session=local-test"}
        self.assertEqual(self.request("GET", "/console/system?camera=COM1", headers)[0], 400)
        status, result = self.request("GET", endpoint, headers)
        self.assertEqual(status, 200)
        self.assertIsNone(result["seen"])
        self.assertFalse(result["online"])
        self.assertIsNone(result["photo"])

    def test_replay_photo_is_visible_before_analysis_and_cannot_mark_esp_online(self):
        save_frame(self.http.output,self.store,None,"cam01","clip",3,"replay",JPEG)
        result = observations(self.http, "cam01")
        self.assertIsNone(result["seen"])
        self.assertEqual(result["photo"]["url"], "/files/cam01/clip/03.jpg")
        self.assertEqual(result["photo"]["source"], "replay")
        self.assertIsNone(observations(self.http, "second")["photo"])
        self.store.outputs("cam01")
        self.assertTrue(observations(self.http, "cam01")["online"])
        with self.store.db() as db:
            db.execute("UPDATE presence SET seen=? WHERE camera='cam01'", (time.time()-31,))
        self.assertFalse(observations(self.http, "cam01")["online"])

    def test_old_capture_and_removed_file(self):
        folder = self.http.output/"cam01"/"legacy"
        self.store.begin_upload(folder, "serial")
        jpeg = folder/"02.jpg"
        jpeg.write_bytes(JPEG)
        self.assertEqual(observations(self.http, "cam01")["photo"]["name"], "legacy/02.jpg")
        jpeg.unlink()
        self.assertIsNone(observations(self.http, "cam01")["photo"])

    def test_model_handles_and_service_connections(self):
        result = observations(self.http, "cam01")
        self.assertFalse(any(result["models"].values()))
        self.assertEqual(result["mqtt"], "disabled")
        self.assertFalse(result["telegram"])
        self.assertGreater(result["disk_free"], 0)
        faces = SimpleNamespace(detector=object(), encoder=object())
        analyzer = SimpleNamespace(detector=SimpleNamespace(net=object()), watch=SimpleNamespace(faces=faces))
        self.http.p2_worker = SimpleNamespace(analyzer=analyzer)
        self.store.channels = ("mqtt","telegram")
        self.http.mqtt_link = SimpleNamespace(client=SimpleNamespace(is_connected=lambda:False))
        self.assertEqual(observations(self.http, "cam01")["mqtt"], "disconnected")
        self.http.mqtt_link.client.is_connected = lambda:True
        result = observations(self.http, "cam01")
        self.assertTrue(all(result["models"].values()) and result["telegram"])
        self.assertEqual(result["mqtt"], "connected")

    def test_periodic_photo_competes_by_time_with_saved_photo(self):
        save_frame(self.http.output,self.store,None,"cam01","test",1,"pir",JPEG)
        def live(at):
            self.http.scene = SimpleNamespace(preview_with_time=lambda camera:(JPEG,"probe1",at))
            return observations(self.http,"cam01")
        self.assertEqual(live(time.time()-5)["photo"]["source"], "pir")
        view = live(time.time()+1)
        self.assertEqual(view["photo"]["url"], "/console/preview?camera=cam01")
        self.assertFalse(view["online"])
        self.assertEqual(self.request("GET", "/console/preview?camera=cam01")[0], 401)
