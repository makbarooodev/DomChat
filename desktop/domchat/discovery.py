"""Discovery perangkat dan ruang lewat UDP broadcast."""
import logging
import socket
import threading
import time

from . import protocol as P

log = logging.getLogger("domchat.discovery")


class Announcer(threading.Thread):
    """Menyiarkan identitas perangkat dan ruang yang di-host secara berkala."""

    def __init__(self, device_id, device_name, get_rooms, port=P.DISCOVERY_PORT,
                 interval=2.0, targets=("255.255.255.255",)):
        super().__init__(daemon=True, name="domchat-announcer")
        self.device_id, self.device_name = device_id, device_name
        self._get_rooms, self._port = get_rooms, port
        self._interval, self._targets = interval, list(targets)
        self._stop_evt = threading.Event()

    def run(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        try:
            while not self._stop_evt.is_set():
                msg = P.make("announce", device_id=self.device_id,
                             device_name=self.device_name, rooms=self._get_rooms())
                data = P.encode(msg)
                for t in self._targets:
                    try:
                        sock.sendto(data, (t, self._port))
                    except OSError as e:
                        log.debug("announce ke %s gagal: %s", t, e)
                self._stop_evt.wait(self._interval)
        finally:
            sock.close()

    def stop(self):
        self._stop_evt.set()


class Listener(threading.Thread):
    """Mendengar announce; menjaga daftar perangkat yang masih aktif."""

    def __init__(self, own_device_id, port=P.DISCOVERY_PORT, ttl=8.0,
                 on_change=None, bind="0.0.0.0"):
        super().__init__(daemon=True, name="domchat-listener")
        self.own_device_id, self._port, self._ttl = own_device_id, port, ttl
        self._on_change, self._bind = on_change, bind
        self._peers, self._lock = {}, threading.Lock()
        self._stop_evt = threading.Event()

    def peers(self):
        with self._lock:
            return [dict(p) for p in self._peers.values()]

    def run(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if hasattr(socket, "SO_REUSEPORT"):
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            except OSError:
                pass
        sock.bind((self._bind, self._port))
        sock.settimeout(1.0)
        try:
            while not self._stop_evt.is_set():
                changed = False
                try:
                    data, addr = sock.recvfrom(8192)
                    changed = self._handle(data, addr[0])
                except socket.timeout:
                    pass
                except OSError:
                    if self._stop_evt.is_set():
                        break
                    continue
                changed = self._prune() or changed
                if changed and self._on_change:
                    try:
                        self._on_change(self.peers())
                    except Exception:
                        log.exception("on_change error")
        finally:
            sock.close()

    def _handle(self, data, ip):
        try:
            msg = P.decode(data)
        except P.ProtocolError:
            return False
        if msg["type"] != "announce" or msg["device_id"] == self.own_device_id:
            return False
        entry = {"device_id": msg["device_id"], "device_name": msg["device_name"],
                 "ip": ip, "rooms": msg["rooms"], "last_seen": time.time()}
        with self._lock:
            old = self._peers.get(msg["device_id"])
            self._peers[msg["device_id"]] = entry
        return (old is None or old["ip"] != ip or old["device_name"] != entry["device_name"]
                or old["rooms"] != entry["rooms"])

    def _prune(self):
        now = time.time()
        with self._lock:
            dead = [k for k, p in self._peers.items() if now - p["last_seen"] > self._ttl]
            for k in dead:
                del self._peers[k]
        return bool(dead)

    def stop(self):
        self._stop_evt.set()
