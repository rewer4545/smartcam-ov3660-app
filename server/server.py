"""Receive OV3660 bursts on the LAN and optionally run YOLOX on the PC."""
import argparse
import getpass
import hmac
import json
import os
import re
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

IDENTIFIER = re.compile(r"[A-Za-z0-9_-]{1,48}")
WINDOWS_DEVICE = re.compile(r"(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])", re.IGNORECASE)
MAX_JPEG_BYTES = 1024 * 1024


class CameraHandler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(5)
        super().setup()

    def reply(self, status, **body):
        data = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        control = getattr(self.server, "control", None)
        if control:
            from console import handle, reply
            if handle(self):
                return
            if self.path == "/mobile" or self.path.startswith(("/mobile/", "/tai-app")):
                from mobile_api import handle_mobile
                if handle_mobile(self):
                    return
            if self.path.startswith("/bridge/"):
                from phone_bridge import handle_bridge
                handle_bridge(self)
                return
            if self.path == "/api/outputs":
                if not hmac.compare_digest(self.headers.get("X-Camera-Token","").encode(), self.server.token):
                    self.reply(401, error="invalid_token")
                    return
                camera = self.headers.get("X-Camera-Id","")
                if not IDENTIFIER.fullmatch(camera) or WINDOWS_DEVICE.fullmatch(camera):
                    self.reply(400, error="invalid_camera")
                    return
                from stream_proxy import record_camera_ip
                record_camera_ip(self.server, camera, self.client_address[0])
                if self.headers.get("X-Output-Protocol")=="2":
                    body = ",".join(map(str,control.outputs(camera)))
                    receipts = getattr(self.server, "usb_receipts", None)
                    if receipts is not None:
                        receipts.record(camera, self.headers.get("X-Config-Receipt", ""))
                else:
                    body = str(control.command(camera)[1])
                reply(self,200,body,"text/plain")
                return
        if self.path == "/health":
            self.reply(200, ok=True, app="ov3660", p5=control is not None, p2=getattr(self.server, "p2_worker", None) is not None)
        else:
            self.reply(404, error="not_found")

    def do_POST(self):
        control = getattr(self.server, "control", None)
        if control and (self.path == "/mobile" or self.path.startswith("/mobile/")):
            from mobile_api import handle_mobile
            if handle_mobile(self):
                return
        if control and self.path.startswith("/bridge/"):
            from phone_bridge import handle_bridge
            handle_bridge(self)
            return
        if control and self.path.startswith("/console/"):
            from console import handle
            if handle(self):
                return
        if control and self.path=="/api/scene" and getattr(self.server,"scene",None):
            from scene import handle_probe
            handle_probe(self)
            return
        if self.path != "/api/frames":
            self.reply(404, error="not_found")
            return
        token = self.headers.get("X-Camera-Token", "").encode("utf-8")
        if not hmac.compare_digest(token, self.server.token):
            self.reply(401, error="invalid_token")
            return
        if self.headers.get_content_type() != "image/jpeg":
            self.reply(415, error="expected_image_jpeg")
            return

        camera = self.headers.get("X-Camera-Id", "")
        event = self.headers.get("X-Event-Id", "")
        frame = self.headers.get("X-Frame-Index", "")
        if not (IDENTIFIER.fullmatch(camera) and not WINDOWS_DEVICE.fullmatch(camera)
                and IDENTIFIER.fullmatch(event) and not WINDOWS_DEVICE.fullmatch(event)
                and re.fullmatch(r"[1-9][0-9]?", frame)):
            self.reply(400, error="invalid_frame_metadata")
            return
        from stream_proxy import record_camera_ip
        record_camera_ip(self.server, camera, self.client_address[0])
        source = self.headers.get("X-Trigger","legacy")
        if source not in ("legacy","serial","pir","replay","retry"):
            self.reply(400, error="invalid_trigger")
            return
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            self.reply(411, error="content_length_required")
            return
        if not 4 < length <= MAX_JPEG_BYTES:
            self.reply(413, error="invalid_image_size")
            return
        try:
            data = self.rfile.read(length)
        except TimeoutError:
            self.reply(408, error="read_timeout")
            return
        if len(data) != length or not (
                data.startswith(b"\xff\xd8\xff") and data.endswith(b"\xff\xd9")):
            self.reply(400, error="invalid_jpeg")
            return

        worker = getattr(self.server,"p2_worker",None)
        if worker and int(frame)>worker.analyzer.settings["expected_frames"]:
            self.reply(400,error="unexpected_frame_index")
            return
        from uploads import save_frame
        try:
            status,path=save_frame(self.server.output,control,worker,camera,event,int(frame),source,data)
        except ValueError as exc:
            self.reply(409,error=str(exc))
            return
        except (OSError,sqlite3.Error):
            self.reply(500,error="storage_error")
            return
        recorder = getattr(self.server, "recorder", None)
        if recorder is not None and source == "pir":
            try:
                recorder.notify_motion(camera, "pir")
            except Exception:
                pass
        self.reply(status, ok=True, path=path.relative_to(self.server.output).as_posix())


def serve(args, output, token, worker=None, control=None, mqtt=None):
    with ThreadingHTTPServer((args.bind, args.port), CameraHandler) as server:
        import secrets
        from usb_receipts import UsbReceipts
        server.usb_receipts = UsbReceipts()
        server.camera_ips = {}
        server.control = control
        server.mqtt_link = mqtt
        server.session = secrets.token_urlsafe(32)
        server.mobile_session = secrets.token_urlsafe(32)
        server.token = token.encode("ascii")
        server.output = output
        server.p2_worker = worker
        recorder = None
        if control and worker:
            from scene import SceneMonitor
            from recorder import RecordingManager
            server.scene = SceneMonitor(control,worker)
            rec_root = getattr(args, "recordings", None) or (output.parent / "recordings")
            recorder = RecordingManager(
                control,
                rec_root,
                token=server.token,
                scene=server.scene,
                detector=getattr(worker.analyzer, "detector", None),
                watch=getattr(worker.analyzer, "watch", None),
                auto_pull=True,
            )
            server.recorder = recorder
            control.on_publish = recorder.handle_publish
        finder = None
        if control and server.token != b"REPLACE_WITH_YOUR_CAMERA_TOKEN":
            from discovery import Discovery, DEFAULT_PORT
            requested = getattr(args, "discovery_port", None)
            udp_port = requested if requested is not None else (0 if args.bind in ("127.0.0.1","localhost") else DEFAULT_PORT)
            if udp_port:
                try:
                    finder = Discovery(args.bind, udp_port, server.server_port, server.token)
                    finder.start()
                    print(f"UDP discovery listening on {args.bind}:{udp_port}", flush=True)
                except OSError:
                    print(f"UDP discovery unavailable on port {udp_port}. HTTP still uses its configured address.", flush=True)
        print(f"Listening on {args.bind}:{server.server_port}. Saving JPEGs in {output}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            if recorder is not None:
                recorder.stop()
            if finder is not None:
                finder.stop()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--discovery-port", type=int, default=None,
                        help="P5 UDP discovery (LAN default 37020, 0 disables). Match firmware if changed.")
    parser.add_argument("--output", type=Path, default=Path(__file__).parent / "captures",
                        help="Root containing camera/event/01.jpg, ...")
    parser.add_argument("--p5", action="store_true", help="P1–P5 with local operator console and alarm rules")
    parser.add_argument("--state", type=Path, default=Path(__file__).parent / "state")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--p2", action="store_true", help="Run P1 reception and P2 analysis together")
    mode.add_argument("--analyze-only", action="store_true", help="Analyze existing P1 captures and exit")
    parser.add_argument("--confidence", type=float, default=0.45)
    parser.add_argument("--min-hits", type=int, default=2, help="Distinct frames to confirm one class")
    parser.add_argument("--frames-per-event", type=int, default=5, help="Match BURST_FRAMES in firmware")
    args = parser.parse_args()
    if args.discovery_port is not None and not 0 <= args.discovery_port <= 65535:
        parser.error("UDP discovery port must be 0 to 65535.")
    output = args.output.resolve()
    if args.analyze_only and not output.is_dir():
        parser.error(f"Capture folder does not exist: {output}")
    output.mkdir(parents=True, exist_ok=True)

    token = None
    if not args.analyze_only:
        token = os.environ.get("CAMERA_TOKEN") or getpass.getpass("Camera token: ")
        if not re.fullmatch(r"[!-~]{16,128}", token):
            parser.error("Use 16–128 printable ASCII characters without spaces for the token.")
    if not (args.p5 or args.p2 or args.analyze_only):
        serve(args, output, token)
        return
    if not (0 < args.confidence < 1 and 2 <= args.min_hits <= args.frames_per_event <= 99):
        parser.error("P2 needs 0 < confidence < 1 and 2 <= min-hits <= frames-per-event <= 99.")
    from p2 import Analyzer, EventWorker, event_directories, exclusive_analyzer
    try:
        from detector import Detector
    except ImportError as exc:
        parser.exit(2, f"P2 dependencies missing. Install requirements-p2.txt or run CHAY_P1_P2.cmd. {exc}\n")
    with exclusive_analyzer(output):
        detector = Detector(args.confidence)
        control = watch = notifier = maintenance = mqtt = None
        if args.p5:
            from actions import Store, Notifier
            from watch import Watch
            from urllib.parse import urlsplit
            channels = []
            if not args.analyze_only and os.getenv("MQTT_HOST"):
                channels.append("mqtt")
            if bool(os.getenv("TELEGRAM_BOT_TOKEN")) != bool(os.getenv("TELEGRAM_CHAT_ID")):
                parser.error("Set both TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID.")
            from sms import Sms
            if Sms.configured():
                channels.append("sms")
            if os.getenv("TELEGRAM_BOT_TOKEN"):
                channels.append("telegram")
            node_url = os.getenv("NODE_RED_URL","").strip()
            if node_url:
                if urlsplit(node_url).scheme not in ("https","http") or not os.getenv("NODE_RED_KEY"):
                    parser.error("Set NODE_RED_URL and NODE_RED_KEY together.")
                channels.append("nodered")
            control = Store(args.state.resolve(),output,channels)
            watch = Watch(args.state.resolve(), control)
            if not args.analyze_only:
                from maintenance import Maintenance
                notifier = Notifier(control)
                if "mqtt" in channels:
                    from mqtt_link import MqttLink
                    mqtt = MqttLink(control)
                    notifier.mqtt = mqtt
                maintenance = Maintenance(control,mqtt)
        analyzer = Analyzer(detector, args.frames_per_event, args.min_hits, args.confidence,
                            watch, effects=bool(args.p5 and not args.analyze_only))
        events = event_directories(output)
        if args.analyze_only:
            changed = checked = failures = 0
            for directory in events:
                checked += 1
                try:
                    if analyzer.analyze(directory) is not None:
                        changed += 1
                except Exception as exc:
                    failures += 1
                    print(f"P2 failed for {directory}: {exc}", flush=True)
            print(f"Checked {checked} events, wrote {changed} reports, errors: {failures}.")
            if failures:
                raise SystemExit(1)
        else:
            worker = EventWorker(analyzer, events)
            worker.thread.start()
            if notifier:
                notifier.start()
                if mqtt: mqtt.start()
                maintenance.start()
            try:
                if control:
                    print(f"Bang dieu khien tren PC: http://127.0.0.1:{args.port}/", flush=True)
                serve(args, output, token, worker, control, mqtt)
            finally:
                worker.stop()
                if notifier:
                    maintenance.stop()
                    notifier.stop()
                    if mqtt: mqtt.stop()


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError) as exc:
        raise SystemExit(str(exc))
