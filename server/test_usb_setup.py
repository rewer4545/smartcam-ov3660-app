import json
import os
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.request import Request, urlopen

from cai_camera import identify, LocalPC, make_profile, parse_ssid, ssid_from_bytes, send_profile, SetupError, wait_online
from server import CameraHandler
from usb_receipts import UsbReceipts

TOKEN="unit-test-only-token"
RECEIPT="4a"*16


class UsbSetup(unittest.TestCase):
    def test_ssid_and_fields(self):
        self.assertEqual(parse_ssid(" BSSID : 11:22:33\n    SSID     : Mạng nhà\n"),"Mạng nhà")
        self.assertEqual(parse_ssid("State : disconnected"),"")
        for codec in ("utf-16","utf-16-le","utf-8-sig"):
            self.assertEqual(ssid_from_bytes("    SSID : Nhà 2,4 GHz".encode(codec)), "Nhà 2,4 GHz")
        for url in ("https://pc/api/frames","http://x:0/api/frames","http://a:b@x/frames"):
            with self.assertRaises(SetupError):
                make_profile("home","12345678",url,TOKEN,"cam01",RECEIPT)
        self.assertEqual(make_profile("home","","http://pc:8000/api/frames",TOKEN,"cam01",RECEIPT)["password"],"")

    def test_reject_other_firmware_and_nvs_error(self):
        class Port:
            def write(self,data): self.tx=data
            def flush(self): pass
            def read_until(self,*_): return self.reply
        port=Port()
        port.reply=b"old camera\n"
        with self.assertRaises(SetupError): identify(port,.01)
        self.assertEqual(port.tx,b"CFG?\n")
        port.reply=b"CFG ERR storage\n"
        with self.assertRaisesRegex(SetupError,"NVS"): send_profile(port,{"ssid":"sample"},.2)

    @unittest.skipUnless(os.name=="posix","OS pseudo-terminal test")
    def test_pyserial_roundtrip_over_os_pty(self):
        import pty
        import serial
        master,slave=pty.openpty()
        try:
            with serial.Serial(os.ttyname(slave),115200,timeout=.1) as port:
                data=make_profile("Nhà","wifi-test","http://192.168.1.2:8000/api/frames",TOKEN,"cam01",RECEIPT)
                seen=[]
                def board():
                    with os.fdopen(os.dup(master),"r+b",buffering=0) as handle:
                        if handle.readline()!=b"CFG?\n": return
                        handle.write(b'CFG INFO {"protocol":1,"device":"123456789abc","password":"***","token":"***"}\n')
                        seen.append(json.loads(handle.readline()[4:]))
                        handle.write(b"CFG OK\n")
                thread=threading.Thread(target=board,daemon=True);thread.start()
                self.assertEqual(identify(port,2)["device"],"123456789abc")
                self.assertTrue(send_profile(port,data,2));thread.join(2)
                self.assertEqual(seen,[data])
        finally:
            os.close(master);os.close(slave)

    def test_wait_and_receipt_visibility(self):
        from unittest.mock import patch
        r=UsbReceipts()
        with patch("usb_receipts.time.monotonic",return_value=10):
            r.record("cam01","bad");r.record("other",RECEIPT)
            self.assertFalse(r.online("cam01",RECEIPT))
            r.record("cam01",RECEIPT)
            self.assertTrue(r.online("cam01",RECEIPT))
        with patch("usb_receipts.time.monotonic",return_value=21):
            self.assertFalse(r.online("cam01",RECEIPT))
        self.assertFalse(wait_online(lambda:False,.01,.003))

    def test_real_p5_handler_requires_authenticated_poll_with_this_receipt(self):
        from actions import Store
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            with ThreadingHTTPServer(("127.0.0.1",0),CameraHandler) as http:
                http.control=Store(root/"state",root/"captures")
                http.token=TOKEN.encode();http.session="session-of-test";http.usb_receipts=UsbReceipts()
                thread=threading.Thread(target=http.serve_forever,kwargs={"poll_interval":.02},daemon=True)
                thread.start()
                try:
                    pc=LocalPC(http.server_port,TOKEN)
                    headers={"X-Camera-Token":TOKEN,"X-Camera-Id":"cam01","X-Output-Protocol":"2"}
                    def poll():
                        with urlopen(Request(pc.url+"/api/outputs",headers=headers),timeout=2) as res:res.read()
                    poll(); self.assertFalse(pc.online("cam01",RECEIPT))
                    headers["X-Config-Receipt"]="b"*32
                    poll(); self.assertFalse(pc.online("cam01",RECEIPT))
                    headers["X-Config-Receipt"]=RECEIPT
                    poll(); self.assertTrue(pc.online("cam01",RECEIPT))
                    self.assertFalse(pc.online("cam02",RECEIPT))
                finally:
                    http.shutdown();thread.join(2)
