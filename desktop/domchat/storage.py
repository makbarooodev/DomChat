"""Penyimpanan lokal SQLite: identitas perangkat, ruang, riwayat pesan."""
import os
import sqlite3
import threading
import time

from . import protocol as P


def default_path():
    base = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, "domchat-lite", "domchat.db")


class Storage:
    def __init__(self, path=None):
        self.path = path or default_path()
        if self.path != ":memory:":
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self._db = sqlite3.connect(self.path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._db.executescript("""
            CREATE TABLE IF NOT EXISTS settings (k TEXT PRIMARY KEY, v TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS rooms (
                room_id TEXT PRIMARY KEY, name TEXT NOT NULL,
                role TEXT NOT NULL, last_used INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS messages (
                message_id TEXT PRIMARY KEY, room_id TEXT NOT NULL,
                sender_id TEXT NOT NULL, sender_name TEXT NOT NULL,
                body TEXT NOT NULL, ts INTEGER NOT NULL,
                status TEXT NOT NULL, outgoing INTEGER NOT NULL);
            CREATE INDEX IF NOT EXISTS idx_msg_room ON messages(room_id, ts);
            """)
            self._db.commit()

    def close(self):
        with self._lock:
            self._db.close()

    # settings
    def get_setting(self, key, default=None):
        with self._lock:
            r = self._db.execute("SELECT v FROM settings WHERE k=?", (key,)).fetchone()
        return r["v"] if r else default

    def set_setting(self, key, value):
        with self._lock:
            self._db.execute("INSERT OR REPLACE INTO settings(k,v) VALUES(?,?)", (key, value))
            self._db.commit()

    def device_id(self):
        did = self.get_setting("device_id")
        if not did:
            did = P.new_id()
            self.set_setting("device_id", did)
        return did

    # rooms
    def upsert_room(self, room_id, name, role):
        with self._lock:
            self._db.execute(
                "INSERT INTO rooms(room_id,name,role,last_used) VALUES(?,?,?,?) "
                "ON CONFLICT(room_id) DO UPDATE SET name=excluded.name, role=excluded.role, "
                "last_used=excluded.last_used", (room_id, name, role, int(time.time())))
            self._db.commit()

    def rooms(self):
        with self._lock:
            return [dict(r) for r in self._db.execute("SELECT * FROM rooms ORDER BY last_used DESC")]

    # messages
    def save_message(self, msg, outgoing, status):
        """True jika pesan baru; False jika message_id sudah ada (duplikat)."""
        with self._lock:
            cur = self._db.execute(
                "INSERT OR IGNORE INTO messages(message_id,room_id,sender_id,sender_name,body,ts,status,outgoing) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (msg["message_id"], msg["room_id"], msg["sender_id"], msg["sender_name"],
                 msg["body"], msg["timestamp"], status, 1 if outgoing else 0))
            self._db.commit()
            return cur.rowcount == 1

    def history(self, room_id, limit=500):
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM (SELECT * FROM messages WHERE room_id=? ORDER BY ts DESC, rowid DESC LIMIT ?) "
                "ORDER BY ts ASC, rowid ASC", (room_id, limit)).fetchall()
        return [dict(r) for r in rows]

    def mark_sent(self, message_id):
        with self._lock:
            self._db.execute("UPDATE messages SET status='sent' WHERE message_id=?", (message_id,))
            self._db.commit()

    def clear_history(self, room_id):
        with self._lock:
            self._db.execute("DELETE FROM messages WHERE room_id=?", (room_id,))
            self._db.commit()
