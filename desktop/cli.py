#!/usr/bin/env python3
"""CLI uji Tahap 1:  cli.py scan | host | join"""
import argparse
import sys
import time

from domchat import protocol as P
from domchat.discovery import Announcer, Listener
from domchat.network import ClientConnection, HostServer


def show(msg):
    print("\r[%s] %s" % (msg["sender_name"], msg["body"]))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("scan", "host", "join"):
        sp = sub.add_parser(name)
        sp.add_argument("--name", default="Debian")
        sp.add_argument("--id", default=P.new_id())
        if name == "scan":
            sp.add_argument("--seconds", type=float, default=5)
        if name == "host":
            sp.add_argument("--room", default="Ruang DomChat")
            sp.add_argument("--port", type=int, default=0)
        if name == "join":
            sp.add_argument("--room", default="", help="sebagian nama ruang")
    a = ap.parse_args()

    if a.cmd == "scan":
        lis = Listener(a.id)
        lis.start()
        time.sleep(a.seconds)
        for p in lis.peers():
            print(p["device_name"], p["ip"], p["rooms"])
        return

    if a.cmd == "host":
        room_id = P.new_id()
        host = HostServer(a.id, a.name, room_id, a.room, port=a.port, on_message=show,
                          on_members=lambda m: print("\r* anggota:", [x["sender_name"] for x in m]))
        host.start()
        ann = Announcer(a.id, a.name, lambda: [host.room_info()])
        ann.start()
        print("Host '%s' di port %d. Ketik pesan, /quit untuk keluar." % (a.room, host.port))
        send = host.send_chat
        stop = host.stop
    else:
        lis = Listener(a.id)
        lis.start()
        target = None
        for _ in range(100):
            for p in lis.peers():
                for r in p["rooms"]:
                    if a.room.lower() in r["room_name"].lower():
                        target = (p["ip"], r["tcp_port"], r["room_id"])
            if target:
                break
            time.sleep(0.1)
        if not target:
            sys.exit("Ruang tidak ditemukan.")
        conn = ClientConnection(a.id, a.name, *target, on_message=show,
                                on_status=lambda s: print("\r* status:", s),
                                on_members=lambda m: print("\r* anggota:", [x["sender_name"] for x in m]))
        conn.start()
        send = lambda body: conn.send_chat(body)
        stop = conn.stop

    try:
        for line in sys.stdin:
            line = line.strip()
            if line == "/quit":
                break
            if line:
                send(line)
    except KeyboardInterrupt:
        pass
    stop()


if __name__ == "__main__":
    main()
