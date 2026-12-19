import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from domchat import protocol as P
from domchat.storage import Storage


class TestStorage(unittest.TestCase):
    def test_persistence_dedup_clear(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "x.db")
            s = Storage(path)
            did = s.device_id()
            s.upsert_room("r1", "Ruang", "host")
            m = P.make_chat("r1", "dev", "Dom", "halo 👋")
            self.assertTrue(s.save_message(m, outgoing=False, status="received"))
            self.assertFalse(s.save_message(m, outgoing=False, status="received"))
            s.close()
            s2 = Storage(path)  # simulasi aplikasi dibuka kembali
            self.assertEqual(s2.device_id(), did)
            self.assertEqual(s2.rooms()[0]["name"], "Ruang")
            h = s2.history("r1")
            self.assertEqual(len(h), 1)
            self.assertEqual(h[0]["body"], "halo 👋")
            s2.clear_history("r1")
            self.assertEqual(s2.history("r1"), [])

    def test_mark_sent_and_limit(self):
        s = Storage(":memory:")
        msgs = [P.make_chat("r", "d", "n", "pesan %d" % i) for i in range(5)]
        for i, m in enumerate(msgs):
            m["timestamp"] = 1000 + i
            s.save_message(m, True, "pending")
        s.mark_sent(msgs[0]["message_id"])
        self.assertEqual([r["body"] for r in s.history("r", 2)], ["pesan 3", "pesan 4"])
        self.assertEqual(s.history("r")[0]["status"], "sent")


if __name__ == "__main__":
    unittest.main()
