"""Private loopback interface for the authenticated Node-RED dashboard."""
import hmac
import json
import os
import re
from urllib.parse import parse_qs,urlsplit

from console import reply, RESERVED, SEGMENT
from mqtt_link import brief, mqtt_command
from actions import ZoneChanged

def handle_bridge(h):
    key = os.getenv("NODE_RED_KEY","")
    if h.client_address[0]!="127.0.0.1" or not key or not hmac.compare_digest(
            key.encode(),h.headers.get("X-Node-Key","").encode()):
        reply(h,403,{"error":"bridge_forbidden"})
        return
    url=urlsplit(h.path)
    q=parse_qs(url.query)
    cam=q.get("camera",["cam01"])[0]
    if not re.fullmatch(SEGMENT,cam) or RESERVED.fullmatch(cam):
        reply(h,400,{"error":"invalid_camera"})
        return
    store=h.server.control
    if h.command=="GET" and url.path=="/bridge/state":
        reply(h,200,brief(store,cam))
    elif h.command=="GET" and url.path=="/bridge/zone":
        reply(h,200,{"ok":True,"zone":store.zone_state(cam)})
    elif h.command=="GET" and url.path=="/bridge/photo":
        event=q.get("event",[""])[0]
        if not re.fullmatch(SEGMENT,event) or RESERVED.fullmatch(event):
            reply(h,400,{"error":"invalid_event"})
            return
        with store.db() as db:
            r=db.execute("SELECT report FROM events WHERE camera=? AND event=?",(cam,event)).fetchone()
        photo=json.loads(r[0] or "{}").get("preview") if r else None
        path=store.output/cam/event/(photo or "")
        if not photo or not re.fullmatch(r"[0-9]{2}\.jpg",photo) or not path.resolve().is_relative_to(store.output) or not path.is_file():
            reply(h,404,{"error":"no_photo"})
        else:
            reply(h,200,path.read_bytes(),"image/jpeg")
    elif h.command=="GET" and url.path=="/bridge/preview":
        monitor=getattr(h.server,"scene",None)
        photo=monitor.preview(cam) if monitor else None
        if photo:
            reply(h,200,photo[0],"image/jpeg",{"X-Frame-Id":photo[1]})
        else:
            reply(h,404,{"error":"no_recent_sample"})
    elif h.command=="GET" and url.path=="/bridge/stream":
        from stream_proxy import proxy_mjpeg
        proxy_mjpeg(h,cam)
    elif h.command=="GET" and url.path=="/bridge/faces":
        from faces import list_people
        try:
            reply(h,200,{"people":list_people(store.path.parent)})
        except (ValueError,OSError) as exc:
            reply(h,500,{"error":"gallery_error","detail":str(exc)})
    elif h.command=="GET" and url.path=="/bridge/faces/avatar":
        from faces import NAME_PATTERN, avatar_path
        name=q.get("name",[""])[0].strip()
        target=avatar_path(store.path.parent,name) if NAME_PATTERN.fullmatch(name) else None
        if target and target.is_file():
            reply(h,200,target.read_bytes(),"image/jpeg")
        else:
            reply(h,404,{"error":"avatar_not_found"})
    elif h.command=="POST" and url.path in ("/bridge/faces","/bridge/faces/delete"):
        max_body = 8 * 1024 * 1024 if url.path == "/bridge/faces" else 1024
        if url.path == "/bridge/faces":
            try:
                h.connection.settimeout(30)
            except OSError:
                pass
        try:
            n=int(h.headers.get("Content-Length","0"))
            if not 2<=n<=max_body or h.headers.get_content_type()!="application/json":
                raise ValueError
            data=json.loads(h.rfile.read(n))
            if not isinstance(data,dict):
                raise ValueError
        except (ValueError,OSError):
            reply(h,400,{"error":"invalid_json","detail":"Dữ liệu gửi lên không hợp lệ."});return
        from faces import EnrollmentError, delete_person, enroll_via_api, list_people
        try:
            if url.path=="/bridge/faces":
                person=enroll_via_api(
                    store.path.parent,
                    data.get("name"),
                    data.get("images"),
                    face=getattr(h.server,"enroll_faces",None),
                )
                reply(h,200,{"ok":True,"person":person,"people":list_people(store.path.parent)})
            else:
                delete_person(store.path.parent,data.get("name"))
                reply(h,200,{"ok":True,"people":list_people(store.path.parent)})
        except KeyError:
            reply(h,404,{"error":"person_not_found","detail":"Không tìm thấy người quen này."})
        except EnrollmentError as exc:
            reply(h,400,{"error":exc.reason,"detail":str(exc),"photo_index":exc.photo_index})
        except (ValueError,OSError,RuntimeError) as exc:
            reply(h,500,{"error":"enroll_failed","detail":str(exc)})
    elif h.command=="POST" and url.path in ("/bridge/silence","/bridge/zone","/bridge/reference"):
        try:
            n=int(h.headers.get("Content-Length","0"))
            if not 1<=n<=1024 or h.headers.get_content_type()!="application/json":
                raise ValueError
            data=json.loads(h.rfile.read(n))
            if not isinstance(data,dict):
                raise ValueError
            if url.path=="/bridge/zone":
                if "rect" not in data or type(data.get("version")) is not int or data["version"]<0:
                    raise ValueError
                zone=store.set_zone(cam,data["rect"],data["version"])
                reply(h,200,{"ok":True,"zone":zone});return
            if url.path=="/bridge/reference":
                monitor=getattr(h.server,"scene",None)
                if not monitor or data.get("reset") is not True:
                    raise ValueError
                monitor.reset(cam)
            else:
                mqtt_command(store,cam,"silence",data)
        except ZoneChanged:
            reply(h,409,{"error":"zone_changed","zone":store.zone_state(cam)});return
        except (ValueError,TypeError):
            reply(h,400,{"error":"bad_command"});return
        reply(h,200,{"ok":True})
    else:
        reply(h,404,{"error":"unknown_route"})
