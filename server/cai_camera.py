"""Cấu hình một OV3660 qua USB và xác nhận chính lần cài này trên server P5."""
import argparse
import getpass
import ipaddress
import json
import os
import re
import secrets
import socket
import subprocess
import time
import warnings
from http.cookiejar import CookieJar
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import (HTTPCookieProcessor, HTTPRedirectHandler, ProxyHandler,
                            Request, build_opener)

import serial
from serial.tools import list_ports


class SetupError(Exception):
    pass


def choose(items, label):
    if len(items) == 1:
        return items[0]
    for i, item in enumerate(items, 1):
        print(f"  {i}. {label(item)}")
    value = input("Chọn số trong danh sách: ").strip()
    if not value.isdecimal() or not 1 <= int(value) <= len(items):
        raise SetupError("Số đã chọn không hợp lệ.")
    return items[int(value)-1]


def choose_port(explicit=None):
    if explicit:
        return explicit
    ports = sorted(list_ports.comports(), key=lambda p:p.device)
    usb = [p for p in ports if p.vid is not None or
           re.search(r"ESP32|USB|CP210|CH34|FTDI", (p.description or ""), re.I)]
    if not ports:
        raise SetupError("Chưa thấy cổng USB. Kiểm tra cáp dữ liệu, driver và cổng COM trong Device Manager.")
    options = usb or ports
    if len(options) > 1:
        print("Có nhiều cổng nối tiếp. Chọn cổng của bo vừa cắm.")
    return choose(options, lambda p:f"{p.device}  {p.description}").device


def identify(port, timeout=10):
    deadline = time.monotonic()+timeout
    next_probe = 0
    while time.monotonic() < deadline:
        if time.monotonic() >= next_probe:
            port.write(b"CFG?\n")
            next_probe = time.monotonic()+1
        line = port.read_until(b"\n", 2048).strip()
        if not line.startswith(b"CFG INFO "):
            continue
        try:
            info = json.loads(line[9:])
            if (isinstance(info, dict) and info.get("protocol") == 1 and
                    re.fullmatch("[a-f0-9]{12}",str(info.get("device","")))):
                return info
        except (UnicodeError, ValueError):
            continue
    raise SetupError("Bo chưa trả lời CFG?. Kiểm tra cổng, đóng Serial Monitor và nạp firmware v3.2 lần đầu.")


def parse_ssid(output):
    for line in output.splitlines():
        match = re.match(r"^\s*SSID\s*:\s*(.+?)\s*$", line, re.I)
        if match:
            return match.group(1)
    return ""


def ssid_from_bytes(raw):
    # Windows can redirect console text as UTF-16, UTF-8 or the active OEM code page.
    encodings = ["utf-8-sig", "oem", "mbcs"]
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings.insert(0, "utf-16")
    elif b"\x00" in raw[:120]:
        encodings.insert(0, "utf-16-le")
    for encoding in encodings:
        try:
            name = parse_ssid(raw.decode(encoding))
        except (UnicodeError, LookupError):
            continue
        if name:
            return name
    return ""


def current_ssid():
    if os.name != "nt":
        return ""
    try:
        result = subprocess.run(["netsh","wlan","show","interfaces"], capture_output=True, timeout=5)
        if result.returncode == 0:
            return ssid_from_bytes(result.stdout)
    except (OSError, subprocess.TimeoutExpired):
        pass
    return ""


def local_addresses():
    try:
        rows = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
    except OSError:
        return []
    values = sorted({ipaddress.IPv4Address(r[4][0]) for r in rows})
    return [str(ip) for ip in values if not (ip.is_loopback or ip.is_link_local or
                                             ip.is_unspecified or ip.is_multicast)]


def select_host():
    values = local_addresses()
    if len(values)>1:
        print("Laptop có nhiều IPv4. Chọn địa chỉ của kết nối cùng mạng với bo.")
    return choose(values,str) if values else input("IPv4 LAN của laptop (xem ipconfig): ").strip()


def prompt(default, label):
    entered = input(f"{label} [{default}]: " if default else f"{label}: ")
    return entered if entered else default


def hidden(label):
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            return getpass.getpass(label)
        except (getpass.GetPassWarning, EOFError):
            raise SetupError("Mở cai_camera.cmd trong cửa sổ có thể nhập mật khẩu ẩn.") from None


def make_profile(ssid, password, url, token, camera, receipt):
    if not (1 <= len(ssid.encode()) <= 32) or any(ord(c)<32 or ord(c)==127 for c in ssid):
        raise SetupError("Tên Wi-Fi cần từ 1 đến 32 byte.")
    if (password and not (8 <= len(password.encode()) <= 63 or re.fullmatch(r"[A-Fa-f0-9]{64}",password))) or any(ord(c)<32 or ord(c)==127 for c in password):
        raise SetupError("Wi-Fi dùng mật khẩu 8–63 byte hoặc 64 ký tự hex. Mạng mở để trống.")
    if not re.fullmatch(r"[!-~]{16,128}",token):
        raise SetupError("CAMERA_TOKEN cần 16–128 ký tự ASCII in được, không có dấu cách.")
    if (not re.fullmatch(r"[A-Za-z0-9_-]{1,48}",camera) or
            re.fullmatch(r"CON|NUL|AUX|PRN|COM[1-9]|LPT[1-9]",camera,re.I)):
        raise SetupError("Mã camera không hợp lệ.")
    parts = urlsplit(url)
    try:
        port = parts.port
        labels = (parts.hostname or "").split(".")
        ok = (url.startswith("http://") and len(url.encode()) <= 256 and
              all(re.fullmatch("[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?",x) for x in labels)
              and re.fullmatch(r"http://[A-Za-z0-9.-]+(?::[0-9]+)?(?:/[A-Za-z0-9._/-]*)?", url)
              and (port is None or 1 <= port <= 65535))
    except ValueError:
        ok = False
    if not ok:
        raise SetupError("URL cần dạng http://IPv4:8000/api/frames và không chứa thông tin đăng nhập.")
    return {"ssid":ssid, "password":password, "server_url":url, "token":token,
            "camera_id":camera, "request_id":receipt}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class LocalPC:
    def __init__(self, port, token):
        self.url=f"http://127.0.0.1:{port}"
        self.client=build_opener(ProxyHandler({}), NoRedirect(), HTTPCookieProcessor(CookieJar()))
        req=Request(self.url+"/console/login", json.dumps({"token":token}).encode(),
                    {"Content-Type":"application/json"})
        try:
            with self.client.open(req,timeout=3):
                pass
        except HTTPError as exc:
            raise SetupError("Laptop từ chối đăng nhập. Kiểm tra CAMERA_TOKEN và phiên bản P5.") from exc
        except OSError as exc:
            raise SetupError("Chưa kết nối được server trên laptop. Mở CHAY_P1_P5.cmd.") from exc

    def online(self, camera, receipt):
        query=urlencode({"camera":camera,"request_id":receipt})
        with self.client.open(self.url+"/console/usb-status?"+query,timeout=2) as res:
            return json.load(res)["online"] is True


def send_profile(port, profile, timeout=8):
    data = json.dumps(profile, ensure_ascii=False, separators=(",",":")).encode("utf-8")
    port.write(b"CFG "+data+b"\n")
    port.flush()
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        line=port.read_until(b"\n",512).strip()
        if line==b"CFG OK":
            return True
        if line.startswith(b"CFG ERR"):
            error = "Không ghi được NVS." if line==b"CFG ERR storage" else "Bo từ chối dữ liệu cấu hình."
            raise SetupError(error)
    return False


def wait_online(check, timeout, interval=.6):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        try:
            if check():
                return True
        except (URLError,OSError):
            pass
        time.sleep(min(interval,max(0,deadline-time.monotonic())))
    return False


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--com",help="Chỉ định cổng nếu cần, ví dụ COM4")
    ap.add_argument("--server-url", help="URL nhận ảnh mà bo sẽ lưu")
    ap.add_argument("--port-pc", type=int,default=8000, help="Cổng HTTP của server trên laptop")
    ap.add_argument("--camera", default=os.getenv("CAMERA_ID") or "cam01")
    ap.add_argument("--cho",type=int,default=75,help="Số giây chờ bo lên mạng")
    args=ap.parse_args()
    if not 1<=args.port_pc<=65535 or args.cho<=0:
        ap.error("Cổng PC hoặc thời gian chờ không hợp lệ.")
    token = os.getenv("CAMERA_TOKEN") or hidden("CAMERA_TOKEN của laptop: ")
    pc = LocalPC(args.port_pc,token)
    receipt = secrets.token_hex(16)
    try:
        pc.online(args.camera,receipt)
    except (OSError, ValueError, KeyError) as exc:
        raise SetupError("Chạy đúng server P5 v3.2 và kiểm tra mã camera rồi thử lại.") from exc
    com=choose_port(args.com)
    print("Đang nhận dạng bo ở",com)
    port=serial.Serial(port=None,baudrate=115200,timeout=.2,write_timeout=4)
    port.dtr=port.rts=False
    port.port=com
    port.open()
    try:
        info=identify(port)
        print("Đã nhận đúng firmware USB. Mã bo",info["device"])
        ssid=prompt(current_ssid(),"Tên Wi-Fi 2,4 GHz")
        password=hidden("Mật khẩu Wi-Fi (mạng mở nhấn Enter): ")
        url=args.server_url or f"http://{select_host()}:{args.port_pc}/api/frames"
        print("Server cho camera",urlsplit(url).hostname or "(chưa có địa chỉ)")
        profile=make_profile(ssid,password,url,token,args.camera,receipt)
        try:
            confirmed=send_profile(port,profile)
        except serial.SerialException:
            # Native USB can disappear as soon as the board reboots. Require the matching HTTP receipt.
            confirmed=False
    finally:
        port.close()
    print("Đã ghi NVS, chờ camera hỏi lệnh…" if confirmed else "Chưa nhận xác nhận qua USB. Đang kiểm tra trên server…")
    if not wait_online(lambda: pc.online(args.camera,receipt),args.cho):
        raise SetupError("Chưa thấy lần cài này online. Kiểm tra mật khẩu Wi-Fi, mạng 2,4 GHz, IP laptop và quyền TCP 8000. Có thể chạy lại cai_camera.cmd.")
    print("Camera",args.camera,"đã online. Server đã nhận lượt hỏi lệnh của cấu hình vừa gửi.")


if __name__=="__main__":
    try:
        main()
    except (SetupError, serial.SerialException, OSError, EOFError, ValueError) as exc:
        # Native exceptions may contain user-controlled serial input or URLs.
        print("Lỗi:",str(exc) if isinstance(exc,SetupError) else "Không thể hoàn tất. Kiểm tra cáp, cổng COM và cấu hình trên laptop.")
        raise SystemExit(1)
    except KeyboardInterrupt:
        print("Đã dừng cài camera.")
        raise SystemExit(1)
