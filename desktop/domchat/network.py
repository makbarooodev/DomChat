"""TCP: HostServer (topologi bintang, host me-relay) dan ClientConnection (auto-reconnect)."""
import collections
import logging
import socket
import threading

from . import protocol as P

log = logging.getLogger("domchat.net")

HOST_IDLE_TIMEOUT = 45.0
CLIENT_READ_TIMEOUT = 30.0
PING_INTERVAL = 10.0
MAX_BACKOFF = 15.0


class SeenCache:
    """Cache message_id terbatas untuk mencegah pesan ganda."""

    def __init__(self, maxlen=2000):
        self._d, self._max, self._lock = collections.OrderedDict(), maxlen, threading.Lock()

    def add(self, key):
        """True jika key baru, False jika duplikat."""
        with self._lock:
            if key in self._d:
                return False
            self._d[key] = True
            if len(self._d) > self._max:
                self._d.popitem(last=False)
            return True


class _Peer:
    def __init__(self, sock):
        self.sock, self.lock = sock, threading.Lock()
        self.device_id, self.name = None, ""

    def send(self, msg):
        try:
            with self.lock:
                self.sock.sendall(P.encode(msg))
            return True
        except OSError:
            self.close()
            return False

    def close(self):
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass


def _err(code, message):
    return P.make("error", code=code, message=message)


class HostServer:
    def __init__(self, device_id, device_name, room_id, room_name, port=0, bind="0.0.0.0",
                 on_message=None, on_members=None, max_members=32):
        self.device_id, self.device_name = device_id, device_name
        self.room_id, self.room_name = room_id, room_name
        self.port, self._bind, self._req_port = 0, bind, port
        self._on_message, self._on_members = on_message, on_members
        self._max = max_members
        self._peers, self._lock = {}, threading.Lock()
        self._seen = SeenCache()
        self._running, self._srv = False, None

    def start(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((self._bind, self._req_port))
        s.listen(8)
        self._srv, self.port, self._running = s, s.getsockname()[1], True
        threading.Thread(target=self._accept_loop, daemon=True, name="domchat-accept").start()

    def stop(self):
        self._running = False
        try:
            self._srv.close()
        except (OSError, AttributeError):
            pass
        with self._lock:
            peers = list(self._peers.values())
        for p in peers:
            p.close()

    def room_info(self):
        with self._lock:
            n = len(self._peers) + 1
        return {"room_id": self.room_id, "room_name": self.room_name,
                "tcp_port": self.port, "members": n}

    def members(self):
        with self._lock:
            others = [{"sender_id": p.device_id, "sender_name": p.name} for p in self._peers.values()]
        return [{"sender_id": self.device_id, "sender_name": self.device_name}] + others

    def send_chat(self, body):
        msg = P.make_chat(self.room_id, self.device_id, self.device_name, body)
        P.validate(msg)
        self._seen.add(msg["message_id"])
        self._broadcast(msg)
        return msg

    # -- internal --
    def _accept_loop(self):
        while self._running:
            try:
                sock, _ = self._srv.accept()
            except OSError:
                break
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            peer = _Peer(sock)
            threading.Thread(target=self._serve, args=(peer,), daemon=True,
                             name="domchat-peer").start()

    def _serve(self, peer):
    peer.sock.settimeout(None)
    peer.sock.setsockopt(
        socket.SOL_SOCKET,
        socket.SO_KEEPALIVE,
        1
    )

    f = peer.sock.makefile("rb")
        joined = False
        try:
            while self._running:
                line = f.readline(P.MAX_LINE_BYTES + 1)
                if not line:
                    break
                if len(line) > P.MAX_LINE_BYTES or not line.endswith(b"\n"):
                    peer.send(_err("too_large", "baris terlalu panjang"))
                    break
                try:
                    msg = P.decode(line)
                except P.ProtocolError as e:
                    peer.send(_err(e.code, e.message))
                    if not joined:
                        break
                    continue
                t = msg["type"]
                if not joined:
                    if t != "join":
                        peer.send(_err("not_joined", "kirim join dahulu"))
                        break
                    if msg["room_id"] != self.room_id:
                        peer.send(_err("room_mismatch", "ruang tidak ditemukan"))
                        break
                    if not self._register(peer, msg):
                        break
                    joined = True
                elif t == "chat":
                    self._on_chat(peer, msg)
                elif t == "ping":
                    peer.send(P.make("pong", sender_id=self.device_id))
                elif t == "leave":
                    break
                else:
                    peer.send(_err("unexpected_type", "tipe tidak diharapkan: " + t))
        except (OSError, ValueError):
            pass
        finally:
            if joined:
                self._unregister(peer)
            peer.close()

    def _register(self, peer, msg):
        sid = msg["sender_id"]
        if sid == self.device_id:
            peer.send(_err("id_conflict", "device_id sama dengan host"))
            return False
        with self._lock:
            if sid not in self._peers and len(self._peers) + 1 >= self._max:
                full = True
            else:
                full = False
                old = self._peers.get(sid)
                peer.device_id, peer.name = sid, msg["sender_name"]
                self._peers[sid] = peer
        if full:
            peer.send(_err("room_full", "ruang penuh"))
            return False
        if old:
            old.close()
        peer.send(P.make("welcome", room_id=self.room_id, room_name=self.room_name,
                         host_id=self.device_id, members=self.members()))
        self._broadcast(P.make("member_joined", room_id=self.room_id, sender_id=sid,
                               sender_name=peer.name), exclude=peer)
        self._notify_members()
        return True

    def _unregister(self, peer):
        with self._lock:
            removed = self._peers.get(peer.device_id) is peer
            if removed:
                del self._peers[peer.device_id]
        if removed:
            self._broadcast(P.make("member_left", room_id=self.room_id,
                                   sender_id=peer.device_id), exclude=peer)
            self._notify_members()

    def _on_chat(self, peer, msg):
        if msg["room_id"] != self.room_id:
            peer.send(_err("room_mismatch", "room_id salah"))
            return
        if msg["sender_id"] != peer.device_id:
            peer.send(_err("spoofed_sender", "sender_id tidak cocok dengan identitas koneksi"))
            return
        msg["sender_name"] = peer.name
        if not self._seen.add(msg["message_id"]):
            return
        self._broadcast(msg, exclude=peer)
        if self._on_message:
            self._on_message(msg)

    def _broadcast(self, msg, exclude=None):
        with self._lock:
            targets = [p for p in self._peers.values() if p is not exclude]
        for p in targets:
            p.send(msg)

    def _notify_members(self):
        if self._on_members:
            try:
                self._on_members(self.members())
            except Exception:
                log.exception("on_members error")


class ClientConnection:
    def __init__(self, device_id, device_name, host, port, room_id,
                 on_message=None, on_status=None, on_members=None, on_sent=None):
        self.device_id, self.device_name = device_id, device_name
        self.host, self.port, self.room_id = host, port, room_id
        self._on_sent = on_sent
        self._on_message, self._on_status, self._on_members = on_message, on_status, on_members
        self.state, self._peer = "idle", None
        self._lock, self._stop = threading.Lock(), threading.Event()
        self._seen, self._outbox = SeenCache(), collections.deque(maxlen=100)
        self._members = []

    def start(self):
        threading.Thread(target=self._run, daemon=True, name="domchat-client").start()
        threading.Thread(target=self._ping_loop, daemon=True, name="domchat-ping").start()

    def stop(self):
        self._stop.set()
        with self._lock:
            peer = self._peer
        if peer:
            peer.send(P.make("leave", room_id=self.room_id, sender_id=self.device_id))
            peer.close()

    def members(self):
        return list(self._members)

    def send_chat(self, body):
        """Mengembalikan (msg, terkirim). Jika offline, pesan masuk outbox dan dikirim saat tersambung lagi."""
        msg = P.make_chat(self.room_id, self.device_id, self.device_name, body)
        P.validate(msg)
        self._seen.add(msg["message_id"])
        with self._lock:
            peer = self._peer if self.state == "connected" else None
        sent = bool(peer and peer.send(msg))
        if not sent:
            self._outbox.append(msg)
        return msg, sent

    def _set_state(self, st):
        self.state = st
        if self._on_status:
            self._on_status(st)

    def _run(self):
        attempt = 0
        while not self._stop.is_set():
            self._set_state("connecting" if attempt == 0 else "reconnecting")
            sock = None
            try:
                sock = socket.create_connection((self.host, self.port), timeout=5)
                sock.settimeout(CLIENT_READ_TIMEOUT)
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                peer = _Peer(sock)
                with self._lock:
                    self._peer = peer
                peer.send(P.make("join", room_id=self.room_id, sender_id=self.device_id,
                                 sender_name=self.device_name))
                f = sock.makefile("rb")
                while not self._stop.is_set():
                    line = f.readline(P.MAX_LINE_BYTES + 1)
                    if not line or len(line) > P.MAX_LINE_BYTES or not line.endswith(b"\n"):
                        break
                    try:
                        msg = P.decode(line)
                    except P.ProtocolError:
                        continue
                    if self._handle(msg):
                        attempt = 0
            except (OSError, ValueError):
                pass
            finally:
                with self._lock:
                    self._peer = None
                if sock:
                    try:
                        sock.close()
                    except OSError:
                        pass
            if self._stop.is_set():
                break
            self._set_state("disconnected")
            attempt += 1
            self._stop.wait(min(2 ** (attempt - 1), MAX_BACKOFF))
        self._set_state("closed")

    def _handle(self, msg):
        t = msg["type"]
        if t == "welcome":
            self._members = msg["members"]
            self._set_state("connected")
            self._flush_outbox()
            self._notify_members()
            return True
        if t == "member_joined":
            self._members = [m for m in self._members if m["sender_id"] != msg["sender_id"]]
            self._members.append({"sender_id": msg["sender_id"], "sender_name": msg["sender_name"]})
            self._notify_members()
        elif t == "member_left":
            self._members = [m for m in self._members if m["sender_id"] != msg["sender_id"]]
            self._notify_members()
        elif t == "chat":
            if self._seen.add(msg["message_id"]) and self._on_message:
                self._on_message(msg)
        elif t == "error" and self._on_status:
            self._on_status("error:" + msg["code"])
        return False

    def _flush_outbox(self):
        with self._lock:
            peer = self._peer
        while self._outbox and peer:
            msg = self._outbox.popleft()
            if not peer.send(msg):
                self._outbox.appendleft(msg)
                break
            if self._on_sent:
                self._on_sent(msg["message_id"])

    def _notify_members(self):
        if self._on_members:
            self._on_members(self.members())

    def _ping_loop(self):
        while not self._stop.wait(PING_INTERVAL):
            with self._lock:
                peer = self._peer if self.state == "connected" else None
            if peer:
                peer.send(P.make("ping", sender_id=self.device_id))
