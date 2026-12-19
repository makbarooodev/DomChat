"""Protokol DomChat Lite v1. Harus identik dengan Protocol.kt di Android."""
import json
import time
import uuid

VERSION = 1
DISCOVERY_PORT = 45454
MAX_LINE_BYTES = 65536
MAX_BODY_BYTES = 4096
MAX_NAME_BYTES = 64
MAX_ID_BYTES = 128


class ProtocolError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


_REQUIRED = {
    "announce": ("device_id", "device_name", "rooms"),
    "join": ("room_id", "sender_id", "sender_name"),
    "welcome": ("room_id", "room_name", "host_id", "members"),
    "member_joined": ("room_id", "sender_id", "sender_name"),
    "member_left": ("room_id", "sender_id"),
    "chat": ("room_id", "sender_id", "sender_name", "message_id", "body"),
    "leave": ("room_id", "sender_id"),
    "ping": ("sender_id",),
    "pong": ("sender_id",),
    "error": ("code", "message"),
}
_ID_KEYS = ("room_id", "sender_id", "message_id", "host_id", "device_id")
_NAME_KEYS = ("sender_name", "device_name", "room_name")


def new_id():
    return uuid.uuid4().hex


def now_ms():
    return int(time.time() * 1000)


def make(type_, **fields):
    msg = {"v": VERSION, "type": type_, "timestamp": now_ms()}
    msg.update(fields)
    return msg


def make_chat(room_id, sender_id, sender_name, body):
    return make("chat", room_id=room_id, sender_id=sender_id,
                sender_name=sender_name, message_id=new_id(), body=body)


def encode(msg):
    return (json.dumps(msg, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")


def _str(msg, key, max_bytes, allow_empty=False):
    v = msg.get(key)
    if not isinstance(v, str):
        raise ProtocolError("bad_field", "%s harus string" % key)
    n = len(v.encode("utf-8"))
    if (n == 0 and not allow_empty) or n > max_bytes:
        raise ProtocolError("bad_field", "%s kosong atau terlalu panjang" % key)


def _int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def validate(msg):
    if not isinstance(msg, dict):
        raise ProtocolError("bad_json", "pesan harus objek JSON")
    if not _int(msg.get("v")) or msg["v"] != VERSION:
        raise ProtocolError("bad_version", "versi protokol tidak didukung")
    t = msg.get("type")
    if t not in _REQUIRED:
        raise ProtocolError("bad_type", "tipe pesan tidak dikenal")
    ts = msg.get("timestamp")
    if not _int(ts) or ts < 0:
        raise ProtocolError("bad_field", "timestamp harus integer")
    for k in _REQUIRED[t]:
        if k not in msg:
            raise ProtocolError("missing_field", "field %s wajib ada" % k)
    for k in _ID_KEYS:
        if k in msg:
            _str(msg, k, MAX_ID_BYTES)
    for k in _NAME_KEYS:
        if k in msg:
            _str(msg, k, MAX_NAME_BYTES)
    if t == "chat":
        _str(msg, "body", MAX_BODY_BYTES)
    elif t == "error":
        _str(msg, "code", MAX_ID_BYTES)
        _str(msg, "message", MAX_BODY_BYTES, allow_empty=True)
    elif t == "welcome":
        if not isinstance(msg["members"], list):
            raise ProtocolError("bad_field", "members harus list")
        for m in msg["members"]:
            if not isinstance(m, dict):
                raise ProtocolError("bad_field", "member tidak valid")
            _str(m, "sender_id", MAX_ID_BYTES)
            _str(m, "sender_name", MAX_NAME_BYTES)
    elif t == "announce":
        if not isinstance(msg["rooms"], list):
            raise ProtocolError("bad_field", "rooms harus list")
        for r in msg["rooms"]:
            if not isinstance(r, dict):
                raise ProtocolError("bad_field", "room tidak valid")
            _str(r, "room_id", MAX_ID_BYTES)
            _str(r, "room_name", MAX_NAME_BYTES)
            p = r.get("tcp_port")
            if not _int(p) or not 1 <= p <= 65535:
                raise ProtocolError("bad_field", "tcp_port tidak valid")
            if not _int(r.get("members")):
                raise ProtocolError("bad_field", "members harus integer")


def decode(data):
    if len(data) > MAX_LINE_BYTES:
        raise ProtocolError("too_large", "pesan terlalu besar")
    try:
        msg = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ProtocolError("bad_json", "bukan JSON UTF-8 yang valid")
    validate(msg)
    return msg
