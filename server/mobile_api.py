"""LAN and remote-tunnel Mobile App API + web UI served directly from Server P5 (no Tailscale/Node-RED required)."""
import hmac
import html
import json
import os
import re
import secrets
import socket
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from actions import ZoneChanged
from console import RESERVED, SEGMENT, reply
from mqtt_link import brief

MOBILE_WEB = Path(__file__).with_name("mobile_web")
APK_FILE = Path(__file__).resolve().parents[1] / "android_app" / "SmartCamOV3660.apk"


def _lan_ip():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 80))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def _download_base_url(handler):
    host = handler.headers.get("Host", "").strip()
    proto = "https" if handler.headers.get("X-Forwarded-Proto", "").lower() == "https" else "http"
    if not host or host.startswith(("127.0.0.1", "localhost")):
        return f"http://{_lan_ip()}:{handler.server.server_port}"
    return f"{proto}://{host}"


def _handle_download(handler, path):
    if handler.command != "GET":
        reply(handler, 405, {"error": "method_not_allowed"})
        return True
    if path == "/tai-app/SmartCamOV3660.apk":
        if not APK_FILE.is_file():
            reply(handler, 404, {"error": "apk_not_found", "detail": "Chưa có tệp SmartCamOV3660.apk."})
            return True
        data = APK_FILE.read_bytes()
        reply(
            handler,
            200,
            data,
            "application/vnd.android.package-archive",
            {"Content-Disposition": 'attachment; filename="SmartCamOV3660.apk"'},
        )
        return True
    base = _download_base_url(handler)
    apk_url = f"{base}/tai-app/SmartCamOV3660.apk"
    if path == "/tai-app/qr.svg":
        from qr_svg import qr_svg
        reply(handler, 200, qr_svg(apk_url), "image/svg+xml; charset=utf-8")
        return True
    if path in ("/tai-app", "/tai-app/"):
        size_kb = round(APK_FILE.stat().st_size / 1024, 1) if APK_FILE.is_file() else 0
        esc_url = html.escape(apk_url, quote=True)
        esc_base = html.escape(base, quote=True)
        page = f"""<!doctype html>
<html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Tải ứng dụng Smart Cam OV3660 (Android)</title>
<style>
body{{margin:0;background:#0b1316;color:#e8f1ee;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;display:flex;justify-content:center;padding:24px 16px}}
.card{{width:100%;max-width:440px;background:#121e23;border:1px solid #1e3239;border-radius:18px;padding:22px;text-align:center}}
h1{{margin:0 0 6px;font-size:1.3rem;color:#f8fafc}}
p{{color:#93aea7;font-size:.88rem;line-height:1.5;margin:0 0 14px}}
.qr{{background:#fff;border-radius:14px;padding:12px;width:220px;height:220px;margin:0 auto 14px;display:flex;align-items:center;justify-content:center}}
.qr img{{width:100%;height:100%;display:block}}
.btn{{display:block;text-decoration:none;background:#059669;color:#fff;font-weight:700;padding:13px 16px;border-radius:12px;margin:10px 0}}
.btn.sec{{background:#182a31;border:1px solid #28424b;color:#a7f3d0}}
.url{{font-family:ui-monospace,Consolas,monospace;font-size:.78rem;background:#0d171b;border:1px solid #223840;padding:8px 10px;border-radius:9px;color:#6ee7b7;word-break:break-all;margin-bottom:14px}}
ol{{text-align:left;font-size:.84rem;color:#b8cdc7;padding-left:20px;line-height:1.6;margin:12px 0 0}}
</style></head><body><div class="card">
<h1>Smart Cam OV3660 (Android)</h1>
<p>Quét mã QR bằng camera điện thoại Android (cùng mạng Wi-Fi) để tải và cài đặt trực tiếp — <strong>không cần Tailscale hay CH Play</strong>.</p>
<div class="qr"><img src="/tai-app/qr.svg" alt="Mã QR tải SmartCamOV3660.apk"></div>
<div class="url">{esc_url}</div>
<a class="btn" href="/tai-app/SmartCamOV3660.apk">Tải SmartCamOV3660.apk ({size_kb} KB)</a>
<a class="btn sec" href="/mobile">Hoặc mở ngay trên trình duyệt (/mobile)</a>
<ol>
<li>Mở file <strong>SmartCamOV3660.apk</strong> vừa tải → chọn <strong>Cài đặt</strong> (cho phép nguồn không xác định 1 lần nếu máy hỏi).</li>
<li>Mở app <strong>Smart Cam OV3660</strong> → nhập <code>CAMERA_TOKEN</code>.</li>
<li>Bấm <strong>Tự tìm trên Wi-Fi</strong> (hoặc nhập <code>{esc_base}</code>) → <strong>Vào qua Wi-Fi</strong>.</li>
</ol></div></body></html>"""
        reply(handler, 200, page, "text/html; charset=utf-8")
        return True
    return False


def _session(server):
    value = getattr(server, "mobile_session", None)
    if not value:
        value = secrets.token_urlsafe(32)
        server.mobile_session = value
    return value


def _token_ok(handler):
    token = handler.headers.get("X-Camera-Token", "")
    if not token:
        auth = handler.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            token = auth[7:].strip()
    return bool(token) and hmac.compare_digest(token.encode("utf-8", "ignore"), handler.server.token)


def _cookie_ok(handler):
    expected = b"mob_session=" + _session(handler.server).encode("ascii")
    for part in handler.headers.get("Cookie", "").split(";"):
        if hmac.compare_digest(part.strip().encode("utf-8", "ignore"), expected):
            return True
    return False


def _origin_ok(handler):
    origin = handler.headers.get("Origin")
    if not origin:
        return True
    host = handler.headers.get("Host", "")
    return origin in (f"http://{host}", f"https://{host}")


def _cameras(store):
    rows = store.recent()
    with store.db() as db:
        scenes = {r["camera"] for r in db.execute("SELECT camera FROM scene_settings")}
        polled = {r[0] for r in db.execute("SELECT camera FROM presence WHERE has_polled=1")}
    return sorted({r["camera"] for r in rows} | scenes | polled | {os.getenv("CAMERA_ID") or "cam01"})


def handle_mobile(handler):
    url = urlsplit(handler.path)
    path = url.path
    if path == "/tai-app" or path.startswith("/tai-app/"):
        return _handle_download(handler, path)
    if not (path == "/mobile" or path.startswith("/mobile/")):
        return False
    store = getattr(handler.server, "control", None)
    if store is None:
        return False

    # Static assets for the mobile app shell (WebView or mobile browser).
    if handler.command == "GET" and path in ("/mobile", "/mobile/", "/mobile/app.css", "/mobile/app.js", "/mobile/manifest.json"):
        asset = {
            "/mobile": ("index.html", "text/html; charset=utf-8"),
            "/mobile/": ("index.html", "text/html; charset=utf-8"),
            "/mobile/app.css": ("app.css", "text/css; charset=utf-8"),
            "/mobile/app.js": ("app.js", "text/javascript; charset=utf-8"),
            "/mobile/manifest.json": ("manifest.json", "application/manifest+json; charset=utf-8"),
        }[path]
        reply(handler, 200, (MOBILE_WEB / asset[0]).read_bytes(), asset[1])
        return True

    by_token = _token_ok(handler)
    by_cookie = _cookie_ok(handler)
    payload = None

    if handler.command == "POST":
        if not by_token and not _origin_ok(handler):
            reply(handler, 403, {"error": "invalid_origin"})
            return True
        if path == "/mobile/logout":
            handler.send_response(200)
            handler.send_header("Set-Cookie", "mob_session=; Path=/mobile; Max-Age=0; HttpOnly; SameSite=Lax")
            handler.send_header("Content-Type", "application/json; charset=utf-8")
            body = b'{"ok":true}'
            handler.send_header("Content-Length", str(len(body)))
            handler.end_headers()
            handler.wfile.write(body)
            return True
        if handler.headers.get_content_type() != "application/json":
            reply(handler, 415, {"error": "expected_json"})
            return True
        max_body = 8 * 1024 * 1024 if path in ("/mobile/faces", "/mobile/faces/check") else 4096
        if path in ("/mobile/faces", "/mobile/faces/check"):
            try:
                handler.connection.settimeout(30)
            except OSError:
                pass
        try:
            size = int(handler.headers.get("Content-Length", "0"))
            if not 2 <= size <= max_body:
                raise ValueError
            payload = json.loads(handler.rfile.read(size))
            if not isinstance(payload, dict):
                raise ValueError
        except (ValueError, OSError):
            reply(handler, 400, {"error": "invalid_json", "detail": "Dữ liệu gửi lên không hợp lệ."})
            return True

        if path == "/mobile/login":
            key = payload.get("token", "")
            if not isinstance(key, str) or not hmac.compare_digest(key.encode("utf-8", "ignore"), handler.server.token):
                reply(handler, 401, {"error": "wrong_token", "detail": "Mã bảo mật (CAMERA_TOKEN) chưa đúng."})
                return True
            body = json.dumps({"ok": True, "cameras": _cameras(store)}, ensure_ascii=False).encode("utf-8")
            handler.send_response(200)
            handler.send_header("Set-Cookie", f"mob_session={_session(handler.server)}; Path=/mobile; HttpOnly; SameSite=Lax")
            handler.send_header("Content-Type", "application/json; charset=utf-8")
            handler.send_header("Cache-Control", "no-store")
            handler.send_header("Content-Length", str(len(body)))
            handler.end_headers()
            handler.wfile.write(body)
            return True

    if not (by_token or by_cookie):
        reply(handler, 401, {"error": "login_required", "detail": "Vui lòng đăng nhập bằng CAMERA_TOKEN."})
        return True

    query = parse_qs(url.query)
    cam = query.get("camera", [os.getenv("CAMERA_ID") or "cam01"])[0]
    if handler.command == "POST" and isinstance(payload, dict) and "camera" in payload:
        cam = payload.get("camera", "")
    if path not in ("/mobile/faces", "/mobile/faces/avatar", "/mobile/faces/delete", "/mobile/faces/check"):
        if not isinstance(cam, str) or not re.fullmatch(SEGMENT, cam) or RESERVED.fullmatch(cam):
            reply(handler, 400, {"error": "invalid_camera"})
            return True

    if handler.command == "GET" and path == "/mobile/state":
        snap = brief(store, cam)
        seen = snap.get("seen")
        from faces import list_people
        try:
            people = list_people(store.path.parent)
        except (ValueError, OSError):
            people = []
        snap["online"] = bool(seen and time.time() - seen <= 30)
        snap["cameras"] = _cameras(store)
        snap["zone"] = store.zone_state(cam)
        snap["people_count"] = len(people)
        recorder = getattr(handler.server, "recorder", None)
        snap["recording"] = recorder.hub(cam).status() if recorder else None
        reply(handler, 200, snap)
    elif handler.command == "GET" and path == "/mobile/photo":
        event = query.get("event", [""])[0]
        if not re.fullmatch(SEGMENT, event) or RESERVED.fullmatch(event):
            reply(handler, 400, {"error": "invalid_event"})
            return True
        with store.db() as db:
            row = db.execute("SELECT report FROM events WHERE camera=? AND event=?", (cam, event)).fetchone()
        photo = json.loads(row[0] or "{}").get("preview") if row else None
        target = store.output / cam / event / (photo or "")
        if not photo or not re.fullmatch(r"[0-9]{2}\.jpg", photo) or not target.resolve().is_relative_to(store.output) or not target.is_file():
            reply(handler, 404, {"error": "no_photo"})
        else:
            if query.get("annotated", ["0"])[0] == "1":
                from recorder import render_event_photo
                data = render_event_photo(target.parent, photo)
            else:
                data = target.read_bytes()
            reply(handler, 200, data, "image/jpeg")
    elif handler.command == "GET" and path == "/mobile/preview":
        is_raw = query.get("raw", ["0"])[0] == "1"
        monitor = getattr(handler.server, "scene", None)
        recorder = getattr(handler.server, "recorder", None)
        photo = None
        if not is_raw and recorder is not None:
            hub_prev = recorder.latest_preview(cam, raw=False)
            if hub_prev:
                photo = (hub_prev[0], hub_prev[1])
        if not photo and monitor is not None:
            photo = monitor.preview(cam)
        if not photo and recorder is not None:
            hub_prev = recorder.latest_preview(cam, raw=is_raw)
            if hub_prev:
                photo = (hub_prev[0], hub_prev[1])
        if photo:
            reply(handler, 200, photo[0], "image/jpeg", {"X-Frame-Id": photo[1]})
        else:
            reply(handler, 404, {"error": "no_recent_sample"})
    elif handler.command == "GET" and path == "/mobile/stream":
        from stream_proxy import proxy_mjpeg
        proxy_mjpeg(handler, cam)
    elif handler.command == "GET" and path == "/mobile/zone":
        reply(handler, 200, {"ok": True, "zone": store.zone_state(cam)})
    elif handler.command == "GET" and path == "/mobile/faces":
        from faces import list_people
        try:
            reply(handler, 200, {"people": list_people(store.path.parent)})
        except (ValueError, OSError) as exc:
            reply(handler, 500, {"error": "gallery_error", "detail": str(exc)})
    elif handler.command == "GET" and path == "/mobile/faces/avatar":
        from faces import NAME_PATTERN, avatar_path
        name = query.get("name", [""])[0].strip()
        target = avatar_path(store.path.parent, name) if NAME_PATTERN.fullmatch(name) else None
        if target and target.is_file():
            reply(handler, 200, target.read_bytes(), "image/jpeg")
        else:
            reply(handler, 404, {"error": "avatar_not_found"})
    elif handler.command == "POST" and path == "/mobile/mode":
        try:
            store.operator(cam, "arm_mode", payload.get("mode"))
            reply(handler, 200, {"ok": True, "mode": store.mode(cam)})
        except ValueError:
            reply(handler, 400, {"error": "invalid_mode"})
    elif handler.command == "POST" and path == "/mobile/silence":
        store.silence(cam)
        reply(handler, 200, {"ok": True})
    elif handler.command == "POST" and path == "/mobile/test":
        store.operator(cam, "siren_test")
        reply(handler, 200, {"ok": True})
    elif handler.command == "POST" and path == "/mobile/zone":
        try:
            version = payload.get("version")
            if version is not None and (type(version) is not int or version < 0):
                raise ValueError("invalid_version")
            zone = store.set_zone(cam, payload["rect"], version)
            reply(handler, 200, {"ok": True, "zone": zone})
        except ZoneChanged:
            reply(handler, 409, {"error": "zone_changed", "zone": store.zone_state(cam)})
        except (ValueError, KeyError):
            reply(handler, 400, {"error": "invalid_zone"})
    elif handler.command == "POST" and path == "/mobile/reference":
        monitor = getattr(handler.server, "scene", None)
        if not monitor or payload.get("reset") is not True:
            reply(handler, 400, {"error": "bad_command"})
        else:
            monitor.reset(cam)
            reply(handler, 200, {"ok": True})
    elif handler.command == "POST" and path == "/mobile/faces/check":
        from faces import EnrollmentError, check_face_via_api
        try:
            res = check_face_via_api(payload.get("image"), face=getattr(handler.server, "enroll_faces", None))
            reply(handler, 200, res)
        except EnrollmentError as exc:
            reply(handler, 200, {"ok": False, "reason": exc.reason, "detail": str(exc)})
        except (ValueError, OSError, RuntimeError) as exc:
            reply(handler, 500, {"error": "check_failed", "detail": str(exc)})
    elif handler.command == "POST" and path == "/mobile/faces":
        from faces import EnrollmentError, enroll_via_api, list_people
        try:
            person = enroll_via_api(
                store.path.parent,
                payload.get("name"),
                payload.get("images"),
                face=getattr(handler.server, "enroll_faces", None),
            )
            reply(handler, 200, {"ok": True, "person": person, "people": list_people(store.path.parent)})
        except EnrollmentError as exc:
            reply(handler, 400, {"error": exc.reason, "detail": str(exc), "photo_index": exc.photo_index})
        except (ValueError, OSError, RuntimeError) as exc:
            reply(handler, 500, {"error": "enroll_failed", "detail": str(exc)})
    elif handler.command == "POST" and path == "/mobile/faces/delete":
        from faces import EnrollmentError, delete_person, list_people
        try:
            delete_person(store.path.parent, payload.get("name"))
            reply(handler, 200, {"ok": True, "people": list_people(store.path.parent)})
        except KeyError:
            reply(handler, 404, {"error": "person_not_found", "detail": "Không tìm thấy người quen này."})
        except EnrollmentError as exc:
            reply(handler, 400, {"error": exc.reason, "detail": str(exc)})
    elif handler.command == "GET" and path in ("/mobile/recordings", "/mobile/recordings/video", "/mobile/recordings/photo"):
        recorder = getattr(handler.server, "recorder", None)
        if recorder is None:
            if path == "/mobile/recordings":
                reply(handler, 200, {"status": {"streaming": False, "recording": False, "auto_record": False, "manual_recording": False, "disk_mb": 0, "max_gb": 5.0}, "recordings": [], "strangers": []})
            else:
                reply(handler, 404, {"error": "recorder_disabled"})
        elif path == "/mobile/recordings":
            reply(handler, 200, recorder.list_data(cam))
        elif path == "/mobile/recordings/video":
            from recorder import serve_media_file
            target, mime = recorder.resolve_video(cam, query.get("id", [""])[0])
            serve_media_file(handler, target, mime or "video/mp4", download=(query.get("download", ["0"])[0] == "1"))
        else:
            from recorder import serve_media_file
            target = recorder.resolve_photo(cam, query.get("file", [""])[0])
            serve_media_file(handler, target, "image/jpeg", download=(query.get("download", ["0"])[0] == "1"))
    elif handler.command == "POST" and path in ("/mobile/recordings/control", "/mobile/recordings/delete"):
        recorder = getattr(handler.server, "recorder", None)
        if recorder is None:
            reply(handler, 503, {"error": "recorder_disabled"})
        elif path.endswith("/control"):
            action = payload.get("action")
            hub = recorder.hub(cam)
            if action == "start":
                hub.start_manual()
            elif action == "stop":
                hub.stop_manual()
            elif action == "auto_on":
                hub.set_auto_record(True)
            elif action == "auto_off":
                hub.set_auto_record(False)
            else:
                reply(handler, 400, {"error": "invalid_action"})
                return True
            reply(handler, 200, {"ok": True, "status": recorder.list_data(cam)["status"]})
        else:
            try:
                if payload.get("photo_id"):
                    recorder.delete_stranger_photo(cam, payload.get("photo_id"))
                else:
                    recorder.delete_recording(cam, payload.get("id"))
                reply(handler, 200, {"ok": True})
            except KeyError:
                reply(handler, 404, {"error": "recording_not_found"})
            except ValueError as exc:
                reply(handler, 400, {"error": str(exc), "detail": "Không thể xóa khi bản ghi đang quay." if str(exc) == "recording_in_progress" else "Mã bản ghi không hợp lệ."})
    else:
        reply(handler, 404, {"error": "not_found"})
    return True
