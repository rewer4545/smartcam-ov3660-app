"""Loopback-only operator API for a single workstation."""
import hmac
import json
import os
import re
from pathlib import Path
from actions import ZoneChanged
from urllib.parse import parse_qs, urlsplit

WEB = Path(__file__).with_name("web")
SEGMENT = r"[A-Za-z0-9_-]{1,48}"
FILE_ROUTE = re.compile(rf"/files/({SEGMENT})/({SEGMENT})/(ket_qua\.html|[0-9]{{2}}\.jpg)")
RESERVED = re.compile(r"(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])", re.I)


def reply(handler, status, data, kind="application/json; charset=utf-8", headers=None):
    if isinstance(data, dict):
        data = json.dumps(data, ensure_ascii=False).encode()
    if isinstance(data, str):
        data = data.encode()
    handler.send_response(status)
    handler.send_header("Content-Type", kind)
    for name,value in (headers or {}).items():
        handler.send_header(name,value)
    handler.send_header("Content-Length", str(len(data)))
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.send_header("Referrer-Policy", "no-referrer")
    if kind.startswith("text/html"):
        handler.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                            "img-src 'self' blob: data:; media-src 'self' blob:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
    handler.end_headers()
    handler.wfile.write(data)


def handle(handler):
    path = urlsplit(handler.path).path
    if not (path in ("/","/app.js","/app.css") or path.startswith(("/console/","/files/"))):
        return False
    store = getattr(handler.server,"control",None)
    if store is None:
        return False
    host = handler.headers.get("Host","")
    if (handler.client_address[0] != "127.0.0.1" or
            host not in (f"127.0.0.1:{handler.server.server_port}", f"localhost:{handler.server.server_port}")):
        reply(handler,403,{"error":"only_on_server_pc"})
        return True
    if path in ("/","/app.css","/app.js") and handler.command == "GET":
        name, mime = {"/":("index.html","text/html; charset=utf-8"), "/app.js":("app.js","text/javascript"),
                      "/app.css":("app.css","text/css")}[path]
        reply(handler,200,(WEB/name).read_bytes(),mime)
        return True
    cookie = handler.headers.get("Cookie","").split(";")
    valid = any(hmac.compare_digest(v.strip().encode(),b"cam_session="+handler.server.session.encode()) for v in cookie)
    if handler.command == "POST":
        origin = handler.headers.get("Origin")
        if ((origin and origin != "http://"+host) or handler.headers.get_content_type() != "application/json"):
            reply(handler,403,{"error":"invalid_origin_or_type"})
            return True
        max_body = 8 * 1024 * 1024 if path in ("/console/faces", "/console/faces/check") else 4096
        if path in ("/console/faces", "/console/faces/check"):
            try:
                handler.connection.settimeout(30)
            except OSError:
                pass
        try:
            size = int(handler.headers.get("Content-Length","0"))
            if not 2 <= size <= max_body:
                raise ValueError
            payload = json.loads(handler.rfile.read(size))
            if not isinstance(payload,dict):
                raise ValueError
        except (ValueError, OSError):
            reply(handler,400,{"error":"invalid_json"})
            return True
        if path == "/console/login":
            key = payload.get("token","")
            if not isinstance(key,str) or not hmac.compare_digest(key.encode(),handler.server.token):
                reply(handler,401,{"error":"wrong_token"})
            else:
                handler.send_response(200)
                handler.send_header("Set-Cookie",f"cam_session={handler.server.session}; Path=/; HttpOnly; SameSite=Strict")
                handler.send_header("Content-Length","0")
                handler.end_headers()
            return True
    if not valid:
        reply(handler,401,{"error":"login_required"})
        return True
    if handler.command == "GET" and path == "/console/events":
        rows = store.recent()
        with store.db() as db:
            camera_scenes={r["camera"]:r["issue"] for r in db.execute("SELECT camera,issue FROM scene_settings")}
            polled = {r[0] for r in db.execute("SELECT camera FROM presence WHERE has_polled=1")}
        cams = sorted({r["camera"] for r in rows} | set(camera_scenes) | polled | {os.getenv("CAMERA_ID") or "cam01"})
        zones={c:store.zone_state(c) for c in cams}
        from faces import list_people
        try:
            people = list_people(store.path.parent)
        except (ValueError, OSError):
            people = []
        recorder = getattr(handler.server, "recorder", None)
        rec_status = {c: recorder.hub(c).status() for c in cams} if recorder else {}
        reply(handler,200,{"events":rows,"modes":{c:store.mode(c) for c in cams},
                           "zones":{c:z["rect"] for c,z in zones.items()},"zone_versions":{c:z["version"] for c,z in zones.items()},
                           "heartbeats":{c:store.heartbeat(c) for c in cams},"scene_issues":camera_scenes,
                           "people_count":len(people),"recordings_status":rec_status})
    elif handler.command == "GET" and path == "/console/usb-status":
        query = parse_qs(urlsplit(handler.path).query)
        camera = query.get("camera", [""])[0]
        receipt = query.get("request_id", [""])[0]
        if not re.fullmatch(SEGMENT,camera) or RESERVED.fullmatch(camera) or not re.fullmatch("[a-f0-9]{32}",receipt):
            reply(handler,400,{"error":"invalid_usb_request"})
        else:
            receipts = getattr(handler.server, "usb_receipts", None)
            reply(handler,200,{"online":bool(receipts and receipts.online(camera,receipt))})
    elif handler.command == "GET" and path in ("/console/system", "/console/preview", "/console/stream"):
        camera = parse_qs(urlsplit(handler.path).query, keep_blank_values=True).get("camera", ["cam01"])[0]
        if not re.fullmatch(SEGMENT, camera) or RESERVED.fullmatch(camera):
            reply(handler, 400, {"error": "invalid_camera"})
        elif path == "/console/system":
            from diagnostics import observations
            reply(handler, 200, observations(handler.server, camera))
        elif path == "/console/stream":
            from stream_proxy import proxy_mjpeg
            proxy_mjpeg(handler, camera)
        else:
            query = parse_qs(urlsplit(handler.path).query, keep_blank_values=True)
            is_raw = query.get("raw", ["0"])[0] == "1"
            scene = getattr(handler.server, "scene", None)
            recorder = getattr(handler.server, "recorder", None)
            preview = None
            if not is_raw and recorder is not None:
                hub_prev = recorder.latest_preview(camera, raw=False)
                if hub_prev:
                    preview = (hub_prev[0], hub_prev[1])
            if not preview and scene is not None:
                preview = scene.preview(camera)
            if not preview and recorder is not None:
                hub_prev = recorder.latest_preview(camera, raw=is_raw)
                if hub_prev:
                    preview = (hub_prev[0], hub_prev[1])
            if preview:
                reply(handler, 200, preview[0], "image/jpeg")
            else:
                reply(handler, 404, {"error": "preview_expired"})
    elif handler.command == "POST" and path in ("/console/zone","/console/silence","/console/mode","/console/test"):
        camera = payload.get("camera")
        if not isinstance(camera,str) or not re.fullmatch(SEGMENT,camera) or RESERVED.fullmatch(camera):
            reply(handler,400,{"error":"invalid_camera"})
        else:
            try:
                if path.endswith("/zone"):
                    version=payload.get("version")
                    if version is not None and (type(version) is not int or version<0):
                        raise ValueError("invalid_version")
                    store.set_zone(camera,payload["rect"],version)
                elif path=="/console/mode":
                    store.operator(camera,"arm_mode",payload.get("mode"))
                elif path=="/console/test":
                    store.operator(camera,"siren_test")
                else:
                    store.silence(camera)
                reply(handler,200,{"ok":True})
            except ZoneChanged:
                reply(handler,409,{"error":"zone_changed","zone":store.zone_state(camera)})
            except (ValueError,KeyError):
                reply(handler,400,{"error":"invalid_zone"})
    elif handler.command == "GET" and path == "/console/faces":
        from faces import list_people
        try:
            reply(handler, 200, {"people": list_people(store.path.parent)})
        except (ValueError, OSError) as exc:
            reply(handler, 500, {"error": "gallery_error", "detail": str(exc)})
    elif handler.command == "GET" and path == "/console/faces/avatar":
        from faces import NAME_PATTERN, avatar_path
        name = parse_qs(urlsplit(handler.path).query).get("name", [""])[0].strip()
        target = avatar_path(store.path.parent, name) if NAME_PATTERN.fullmatch(name) else None
        if target and target.is_file():
            reply(handler, 200, target.read_bytes(), "image/jpeg")
        else:
            reply(handler, 404, {"error": "avatar_not_found"})
    elif handler.command == "POST" and path == "/console/faces/check":
        from faces import EnrollmentError, check_face_via_api
        try:
            res = check_face_via_api(payload.get("image"), face=getattr(handler.server, "enroll_faces", None))
            reply(handler, 200, res)
        except EnrollmentError as exc:
            reply(handler, 200, {"ok": False, "reason": exc.reason, "detail": str(exc)})
        except (ValueError, OSError, RuntimeError) as exc:
            reply(handler, 500, {"error": "check_failed", "detail": str(exc)})
    elif handler.command == "POST" and path == "/console/faces":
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
    elif handler.command == "POST" and path == "/console/faces/delete":
        from faces import EnrollmentError, delete_person, list_people
        try:
            delete_person(store.path.parent, payload.get("name"))
            reply(handler, 200, {"ok": True, "people": list_people(store.path.parent)})
        except KeyError:
            reply(handler, 404, {"error": "person_not_found", "detail": "Không tìm thấy người quen này."})
        except EnrollmentError as exc:
            reply(handler, 400, {"error": exc.reason, "detail": str(exc)})
    elif handler.command == "GET" and path in ("/console/recordings", "/console/recordings/video", "/console/recordings/photo"):
        query = parse_qs(urlsplit(handler.path).query, keep_blank_values=True)
        camera = query.get("camera", [os.getenv("CAMERA_ID") or "cam01"])[0]
        if not re.fullmatch(SEGMENT, camera) or RESERVED.fullmatch(camera):
            reply(handler, 400, {"error": "invalid_camera"})
        else:
            recorder = getattr(handler.server, "recorder", None)
            if recorder is None:
                if path == "/console/recordings":
                    reply(handler, 200, {"status": {"streaming": False, "recording": False, "auto_record": False, "manual_recording": False, "disk_mb": 0, "max_gb": 5.0}, "recordings": [], "strangers": []})
                else:
                    reply(handler, 404, {"error": "recorder_disabled"})
            elif path == "/console/recordings":
                reply(handler, 200, recorder.list_data(camera))
            elif path == "/console/recordings/video":
                from recorder import serve_media_file
                target, mime = recorder.resolve_video(camera, query.get("id", [""])[0])
                serve_media_file(handler, target, mime or "video/mp4", download=(query.get("download", ["0"])[0] == "1"))
            else:
                from recorder import serve_media_file
                target = recorder.resolve_photo(camera, query.get("file", [""])[0])
                serve_media_file(handler, target, "image/jpeg", download=(query.get("download", ["0"])[0] == "1"))
    elif handler.command == "POST" and path in ("/console/recordings/control", "/console/recordings/delete"):
        camera = payload.get("camera") or (os.getenv("CAMERA_ID") or "cam01")
        recorder = getattr(handler.server, "recorder", None)
        if not isinstance(camera, str) or not re.fullmatch(SEGMENT, camera) or RESERVED.fullmatch(camera):
            reply(handler, 400, {"error": "invalid_camera"})
        elif recorder is None:
            reply(handler, 503, {"error": "recorder_disabled"})
        elif path.endswith("/control"):
            action = payload.get("action")
            hub = recorder.hub(camera)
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
            reply(handler, 200, {"ok": True, "status": recorder.list_data(camera)["status"]})
        else:
            try:
                if payload.get("photo_id"):
                    recorder.delete_stranger_photo(camera, payload.get("photo_id"))
                else:
                    recorder.delete_recording(camera, payload.get("id"))
                reply(handler, 200, {"ok": True})
            except KeyError:
                reply(handler, 404, {"error": "recording_not_found"})
            except ValueError as exc:
                reply(handler, 400, {"error": str(exc), "detail": "Không thể xóa khi bản ghi đang quay." if str(exc) == "recording_in_progress" else "Mã bản ghi không hợp lệ."})
    elif handler.command == "GET" and (match := FILE_ROUTE.fullmatch(path)):
        camera,event,name = match.groups()
        file = store.output / camera / event / name
        if RESERVED.fullmatch(camera) or RESERVED.fullmatch(event) or not file.resolve().is_relative_to(store.output) or not file.is_file():
            reply(handler,404,{"error":"file_not_found"})
        else:
            annotated = name.endswith("jpg") and parse_qs(urlsplit(handler.path).query).get("annotated", ["0"])[0] == "1"
            if annotated:
                from recorder import render_event_photo
                data = render_event_photo(file.parent, name)
            else:
                data = file.read_bytes()
            reply(handler,200,data,"image/jpeg" if name.endswith("jpg") else "text/html; charset=utf-8")
    else:
        reply(handler,404,{"error":"not_found"})
    return True
