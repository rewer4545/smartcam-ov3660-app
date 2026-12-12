"""Authenticated MJPEG live stream proxy from ESP32-S3 port 81 to PC console and phone bridge."""
import http.client
import ipaddress
import socket

STREAM_PORT = 81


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
    ips[camera] = str(ip)


def proxy_mjpeg(handler, camera):
    from console import reply

    ips = getattr(handler.server, "camera_ips", None) or {}
    cam_ip = ips.get(camera)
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
