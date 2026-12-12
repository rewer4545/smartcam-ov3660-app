"""Authenticated MJPEG live stream proxy (via single-pull Stream Hub when enabled) from ESP32-S3 port 81."""
import http.client
import ipaddress
import socket

STREAM_PORT = 81
BOUNDARY = b"123456789000000000000987654321"
STREAM_CT = "multipart/x-mixed-replace;boundary=123456789000000000000987654321"


def record_camera_ip(server, camera, address):
    """Remember the latest LAN IPv4 seen from an authenticated ESP32 request."""
    try:
        ip = ipaddress.IPv4Address(address)
    except ValueError:
        return
    if ip.is_unspecified or ip.is_multicast:
        return
    ips = getattr(server, "camera_ips", None)
    if ips is None:
        ips = {}
        server.camera_ips = ips
    ip_text = str(ip)
    ips[camera] = ip_text
    recorder = getattr(server, "recorder", None)
    if recorder is not None:
        recorder.set_camera_ip(camera, ip_text)


def _stream_from_hub(handler, hub):
    from console import reply

    hub.subscribe_enter()
    try:
        seq, first = hub.next_frame(0, timeout=10.0)
        if not first:
            reply(handler, 502, {"error": "camera_stream_unreachable"})
            return
        handler.send_response(200)
        handler.send_header("Content-Type", STREAM_CT)
        handler.send_header("Cache-Control", "no-store")
        handler.send_header("X-Content-Type-Options", "nosniff")
        handler.send_header("Connection", "close")
        handler.end_headers()
        handler.close_connection = True
        try:
            handler.connection.settimeout(15)
            handler.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        frame = first
        try:
            while frame:
                part = (
                    b"\r\n--" + BOUNDARY +
                    b"\r\nContent-Type: image/jpeg\r\nContent-Length: " +
                    str(len(frame)).encode("ascii") + b"\r\n\r\n"
                )
                handler.wfile.write(part)
                handler.wfile.write(frame)
                handler.wfile.flush()
                seq, frame = hub.next_frame(seq, timeout=10.0)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            pass
    finally:
        hub.subscribe_exit()


def proxy_mjpeg(handler, camera):
    from console import reply

    ips = getattr(handler.server, "camera_ips", None) or {}
    cam_ip = ips.get(camera)
    recorder = getattr(handler.server, "recorder", None)
    if recorder is not None:
        hub = recorder.hub(camera)
        if cam_ip:
            hub.set_ip(cam_ip)
        elif hub.latest_preview() is None:
            reply(handler, 404, {"error": "camera_stream_offline"})
            return
        _stream_from_hub(handler, hub)
        return
    if not cam_ip:
        reply(handler, 404, {"error": "camera_stream_offline"})
        return
    token = getattr(handler.server, "token", b"").decode("ascii", "ignore")
    conn = http.client.HTTPConnection(cam_ip, STREAM_PORT, timeout=10)
    try:
        conn.request("GET", "/stream", headers={"X-Camera-Token": token})
        upstream = conn.getresponse()
        content_type = upstream.getheader("Content-Type", "")
        if upstream.status != 200 or not content_type.lower().startswith("multipart/x-mixed-replace"):
            upstream.read()
            reply(handler, 502, {"error": "camera_stream_rejected", "status": upstream.status})
            return
        handler.send_response(200)
        handler.send_header("Content-Type", content_type)
        handler.send_header("Cache-Control", "no-store")
        handler.send_header("X-Content-Type-Options", "nosniff")
        handler.send_header("Connection", "close")
        handler.end_headers()
        handler.close_connection = True
        try:
            handler.connection.settimeout(15)
            handler.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        while True:
            chunk = upstream.read(8192)
            if not chunk:
                break
            handler.wfile.write(chunk)
            handler.wfile.flush()
    except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
        pass
    except OSError:
        try:
            reply(handler, 502, {"error": "camera_stream_unreachable"})
        except OSError:
            pass
    finally:
        conn.close()
