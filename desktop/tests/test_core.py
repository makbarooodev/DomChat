import json
import os
import socket
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from domchat import protocol as P
from domchat.discovery import Announcer, Listener
from domchat.network import ClientConnection, HostServer

SPEC = os.path.join(os.path.dirname(__file__), "..", "..", "protocol", "specification.json")
DPORT = 45999


def wait_for(cond, timeout=8.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


class Collector:
    def __init__(self):
        self.msgs, self.states = [], []

    def on_message(self, m):
        self.msgs.append(m)

    def on_status(self, s):
        self.states.append(s)


def raw_join(port, room_id, dev_id, name="Raw"):
    s = socket.create_connection(("127.0.0.1", port), timeout=3)
    f = s.makefile("rb")
    s.sendall(P.encode(P.make("join", room_id=room_id, sender_id=dev_id, sender_name=name)))
    welcome = P.decode(f.readline())
    return s, f, welcome


class TestProtocol(unittest.TestCase):
    def test_vectors(self):
        vec = json.load(open(SPEC, encoding="utf-8"))["vectors"]
        for line in vec["valid"]:
            P.decode(line.encode("utf-8"))
        for line in vec["invalid"]:
            with self.assertRaises(P.ProtocolError, msg=line):
                P.decode(line.encode("utf-8"))

    def test_roundtrip_unicode(self):
        m = P.make_chat("r", "d", "Dom", "Halo 👋 dunia")
        self.assertEqual(P.decode(P.encode(m))["body"], "Halo 👋 dunia")

    def test_body_limit(self):
        with self.assertRaises(P.ProtocolError):
            P.validate(P.make_chat("r", "d", "n", "x" * (P.MAX_BODY_BYTES + 1)))


class TestDiscovery(unittest.TestCase):
    def test_announce_seen(self):
        rooms = [{"room_id": "r1", "room_name": "Ruang", "tcp_port": 5000, "members": 1}]
        ann = Announcer("devA", "Laptop", lambda: rooms, port=DPORT, interval=0.2, targets=["127.0.0.1"])
        lis = Listener("devB", port=DPORT, ttl=1.0)
        lis.start(); ann.start()
        self.assertTrue(wait_for(lambda: any(p["device_id"] == "devA" for p in lis.peers())))
        self.assertEqual(lis.peers()[0]["rooms"][0]["tcp_port"], 5000)
        ann.stop()
        self.assertTrue(wait_for(lambda: not lis.peers(), 5))  # kedaluwarsa setelah TTL
        lis.stop()


class TestChat(unittest.TestCase):
    def setUp(self):
        self.hc = Collector()
        self.host = HostServer("host1", "Host", "room1", "Ruang", on_message=self.hc.on_message)
        self.host.start()

    def tearDown(self):
        self.host.stop()

    def client(self, dev, name):
        c = Collector()
        conn = ClientConnection(dev, name, "127.0.0.1", self.host.port, "room1",
                                on_message=c.on_message, on_status=c.on_status)
        conn.start()
        self.assertTrue(wait_for(lambda: conn.state == "connected"))
        return conn, c

    def test_relay_two_way(self):
        a, ca = self.client("a", "Alice")
        b, cb = self.client("b", "Bob")
        a.send_chat("halo")
        self.assertTrue(wait_for(lambda: len(self.hc.msgs) == 1 and len(cb.msgs) == 1))
        self.host.send_chat("balasan")
        self.assertTrue(wait_for(lambda: len(ca.msgs) == 1 and len(cb.msgs) == 2))
        time.sleep(0.3)
        self.assertEqual(len(ca.msgs), 1)       # tidak ada echo ke pengirim
        self.assertEqual(len(self.hc.msgs), 1)  # tidak ada duplikat
        self.assertEqual(len(self.host.members()), 3)
        a.stop(); b.stop()
        self.assertTrue(wait_for(lambda: len(self.host.members()) == 1))

    def test_duplicate_prevented(self):
        s, f, _ = raw_join(self.host.port, "room1", "x")
        m = P.make_chat("room1", "x", "Raw", "sekali")
        s.sendall(P.encode(m) + P.encode(m))
        self.assertTrue(wait_for(lambda: len(self.hc.msgs) >= 1))
        time.sleep(0.3)
        self.assertEqual(len(self.hc.msgs), 1)
        s.close()

    def test_spoofed_sender_rejected(self):
        s, f, _ = raw_join(self.host.port, "room1", "x")
        s.sendall(P.encode(P.make_chat("room1", "orang_lain", "Palsu", "hai")))
        self.assertEqual(P.decode(f.readline())["code"], "spoofed_sender")
        self.assertEqual(self.hc.msgs, [])
        s.close()

    def test_wrong_room_rejected(self):
        s = socket.create_connection(("127.0.0.1", self.host.port), timeout=3)
        s.sendall(P.encode(P.make("join", room_id="salah", sender_id="x", sender_name="X")))
        self.assertEqual(P.decode(s.makefile("rb").readline())["code"], "room_mismatch")
        s.close()

    def test_oversized_line_closed(self):
        s = socket.create_connection(("127.0.0.1", self.host.port), timeout=3)
        s.sendall(b"x" * (P.MAX_LINE_BYTES + 10) + b"\n")
        self.assertEqual(P.decode(s.makefile("rb").readline())["code"], "too_large")
        s.close()

    def test_reconnect_and_outbox(self):
        a, ca = self.client("a", "Alice")
        a._peer.close()  # simulasi koneksi putus
        self.assertTrue(wait_for(lambda: a.state != "connected", 3))
        _, sent = a.send_chat("saat offline")
        self.assertFalse(sent)
        self.assertTrue(wait_for(lambda: a.state == "connected", 10))
        self.assertTrue(wait_for(lambda: any(m["body"] == "saat offline" for m in self.hc.msgs)))
        self.assertIn("reconnecting", ca.states)
        a.stop()


if __name__ == "__main__":
    unittest.main(verbosity=2)
