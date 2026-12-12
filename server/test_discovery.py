import hashlib
import hmac
import socket
import unittest
from discovery import Discovery, reply_for, verify_request

KEY=b"local-fixture-token-OV3660"
NONCE=b"00112233445566778899aabbccddeeff"
FIND=b"OV3660-FIND/1 "+NONCE+b" cam01 088e491c730356c9e6ff8e6942e245c084638e8303239d04d571752c6ee66a9f"


class ServerDiscovery(unittest.TestCase):
    def test_same_vector_as_firmware(self):
        req=verify_request(FIND,KEY)
        self.assertEqual(req,(NONCE,b"cam01"))
        answer=reply_for(KEY,req,"192.168.1.24",8000)
        self.assertEqual(answer,b"OV3660-HERE/1 "+NONCE+b" cam01 192.168.1.24 8000 cfacacc6fa5bf4ef295d691a4eab5331f1e901338f18ef1469d73a08ae9c2c1a")

    def test_only_signed_well_formed_requests(self):
        for packet in (FIND[:-1],FIND.replace(b"cam01",b"cam02"),FIND+b" ",FIND.replace(b"cam01",b"LPT1"),
                       FIND.replace(NONCE,b"0"),b"",b"A"*257):
            self.assertIsNone(verify_request(packet,KEY))
        self.assertIsNone(verify_request(FIND,b"other-local-test-key"))

    def test_udp_socket_and_stop(self):
        listener=Discovery("127.0.0.1",0,9123,KEY)
        udp_port=listener.udp.getsockname()[1]
        listener.start()
        try:
            with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as client:
                client.settimeout(.2)
                client.sendto(FIND[:-1],("127.0.0.1",udp_port))
                with self.assertRaises(socket.timeout): client.recvfrom(300)
                client.sendto(FIND,("127.0.0.1",udp_port))
                packet,peer=client.recvfrom(300)
            self.assertEqual(peer,("127.0.0.1",udp_port))
            fields=packet.split()
            self.assertEqual(fields[:5],[b"OV3660-HERE/1",NONCE,b"cam01",b"127.0.0.1",b"9123"])
            self.assertTrue(hmac.compare_digest(fields[5],hmac.new(KEY,b"|".join(fields[1:5]),hashlib.sha256).hexdigest().encode()))
        finally:
            listener.stop()
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as check:
            check.bind(("127.0.0.1",udp_port))
