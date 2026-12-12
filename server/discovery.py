"""Find the local P5 HTTP endpoint after a DHCP address change (UDP/IPv4)."""
import hashlib
import hmac
import ipaddress
import re
import socket
import threading

DEFAULT_PORT = 37020
MAX_PACKET = 256
FIND = re.compile(rb"OV3660-FIND/1 ([a-f0-9]{32}) ([A-Za-z0-9_-]{1,48}) ([a-f0-9]{64})")
RESERVED = re.compile(rb"(?:CON|AUX|PRN|NUL|(?:COM|LPT)[1-9])", re.I)


def signature(key, payload):
    return hmac.new(key, payload, hashlib.sha256).hexdigest().encode("ascii")


def verify_request(packet, key):
    match = FIND.fullmatch(packet)
    if not match:
        return None
    nonce, camera, given = match.groups()
    if RESERVED.fullmatch(camera):
        return None
    expected = signature(key, b"find|" + nonce + b"|" + camera)
    return (nonce, camera) if hmac.compare_digest(given, expected) else None


def reply_for(key, request, ip, http_port):
    nonce, camera = request
    endpoint = str(ipaddress.IPv4Address(ip)).encode("ascii")
    fields = (nonce, camera, endpoint, str(http_port).encode("ascii"))
    return b"OV3660-HERE/1 " + b" ".join((*fields, signature(key, b"|".join(fields))))


class Discovery:
    def __init__(self, bind, udp_port, http_port, key):
        self.bind = bind
        self.http_port = http_port
        self.key = key
        self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.udp.bind((bind, udp_port))
            self.udp.settimeout(.25)
        except OSError:
            self.udp.close()
            raise
        self.stopping = threading.Event()
        self.thread = threading.Thread(name="camera-discovery", target=self.run, daemon=True)

    def start(self):
        self.thread.start()

    def stop(self):
        self.stopping.set()
        self.thread.join()
        self.udp.close()

    def address_for(self, peer):
        if self.bind not in ("","0.0.0.0"):
            return self.udp.getsockname()[0]
        # Choose the local interface the kernel would use to reply to this ESP.
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
            route.connect(peer)
            return route.getsockname()[0]

    def run(self):
        while not self.stopping.is_set():
            try:
                packet, peer = self.udp.recvfrom(MAX_PACKET + 1)
                parsed = verify_request(packet, self.key)
                if parsed:
                    ip = self.address_for(peer)
                    self.udp.sendto(reply_for(self.key, parsed, ip, self.http_port), peer)
            except socket.timeout:
                continue
            except OSError:
                # A Wi-Fi interface may go down or move during a query.
                self.stopping.wait(.05)
