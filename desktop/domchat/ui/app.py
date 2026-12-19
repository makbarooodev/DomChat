"""GUI Tkinter DomChat Lite. Semua event jaringan lewat queue agar thread-safe."""
import queue
import time
import tkinter as tk
import tkinter.font as tkfont
from concurrent.futures import ThreadPoolExecutor
from tkinter import messagebox, simpledialog

from .. import protocol as P
from ..discovery import Announcer, Listener
from ..network import ClientConnection, HostServer
from ..storage import Storage

THEMES = {
    "dark": dict(bg="#0d0d0d", panel="#161616", fg="#f2f2f2", muted="#8a8a8a",
                 entry="#1f1f1f", accent="#e53935", sel="#2a2a2a"),
    "light": dict(bg="#fafafa", panel="#ececec", fg="#111111", muted="#6b6b6b",
                  entry="#ffffff", accent="#e53935", sel="#d6d6d6"),
}
STATE_STYLE = {
    "connected": ("#43a047", "Tersambung"),
    "connecting": ("#fb8c00", "Menyambung..."),
    "reconnecting": ("#fb8c00", "Menyambung ulang..."),
    "disconnected": ("#e53935", "Terputus"),
    "closed": ("#8a8a8a", "Tidak tersambung"),
    "idle": ("#8a8a8a", "Tidak tersambung"),
}


def pick_font_family(root):
    fams = set(tkfont.families(root))
    for f in ("Montserrat", "DejaVu Sans", "Liberation Sans"):
        if f in fams:
            return f
    return tkfont.nametofont("TkDefaultFont").actual()["family"]


class App:
    def __init__(self, root, storage=None):
        self.root = root
        self.db = storage or Storage()
        self.device_id = self.db.device_id()
        self.user_name = self.db.get_setting("user_name", "Debian")
        self.theme_name = self.db.get_setting("theme", "dark")
        self.q = queue.Queue()
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.host = None
        self.client = None
        self.session_room = None      # room_id sesi aktif
        self.current_room = None      # room_id yang sedang ditampilkan
        self.items = []               # baris Listbox ruang
        self.unread = {}
        self.fullscreen = False

        family = pick_font_family(root)
        self.f_norm = tkfont.Font(root, family=family, size=9)
        self.f_bold = tkfont.Font(root, family=family, size=9, weight="bold")
        self.f_small = tkfont.Font(root, family=family, size=8)

        root.title("DomChat Lite")
        root.geometry("600x300")
        root.minsize(420, 240)
        self._build_menu()
        self._build_widgets()
        self.apply_theme()

        self.listener = Listener(self.device_id, on_change=lambda peers: self.q.put(("disc",)))
        self.listener.start()
        self.announcer = Announcer(self.device_id, self.user_name, self._rooms_for_announce)
        self.announcer.start()

        root.bind("<F11>", lambda e: self.toggle_fullscreen())
        root.bind("<Escape>", lambda e: self.toggle_fullscreen(False))
        root.protocol("WM_DELETE_WINDOW", self.quit)
        self.refresh_rooms()
        self.set_state("idle")
        self._poll()

    # ---------- UI ----------
    def _build_menu(self):
        self.menubar = tk.Menu(self.root)
        m_app = tk.Menu(self.menubar, tearoff=0)
        m_app.add_command(label="Nama pengguna...", command=self.ask_name)
        m_app.add_command(label="Ganti tema (gelap/terang)", command=self.toggle_theme)
        m_app.add_command(label="Layar penuh (F11)", command=self.toggle_fullscreen)
        m_app.add_separator()
        m_app.add_command(label="Keluar aplikasi", command=self.quit)
        m_room = tk.Menu(self.menubar, tearoff=0)
        m_room.add_command(label="Buat ruang...", command=self.create_room)
        m_room.add_command(label="Keluar dari ruang", command=self.leave_session)
        m_room.add_command(label="Hapus riwayat ruang ini", command=self.clear_history)
        self.menubar.add_cascade(label="Aplikasi", menu=m_app)
        self.menubar.add_cascade(label="Ruang", menu=m_room)
        self.root.config(menu=self.menubar)

    def _build_widgets(self):
        r = self.root
        r.columnconfigure(1, weight=1)
        r.rowconfigure(0, weight=1)
        self.side = tk.Frame(r, width=190)
        self.side.grid(row=0, column=0, sticky="ns")
        self.side.grid_propagate(False)
        self.side.rowconfigure(1, weight=3)
        self.side.rowconfigure(3, weight=1)
        self.side.columnconfigure(0, weight=1)
        self.lbl_rooms = tk.Label(self.side, text="RUANG", anchor="w", font=self.f_small)
        self.lbl_rooms.grid(row=0, column=0, sticky="ew", padx=8, pady=(6, 2))
        self.lst_rooms = tk.Listbox(self.side, borderwidth=0, highlightthickness=0,
                                    activestyle="none", exportselection=False, font=self.f_norm)
        self.lst_rooms.grid(row=1, column=0, sticky="nsew", padx=4)
        self.lst_rooms.bind("<<ListboxSelect>>", self.on_select_room)
        self.lst_rooms.bind("<Double-Button-1>", self.on_open_room)
        self.lst_rooms.bind("<Return>", self.on_open_room)
        self.lbl_dev = tk.Label(self.side, text="PERANGKAT", anchor="w", font=self.f_small)
        self.lbl_dev.grid(row=2, column=0, sticky="ew", padx=8, pady=(6, 2))
        self.lst_dev = tk.Listbox(self.side, borderwidth=0, highlightthickness=0,
                                  activestyle="none", exportselection=False, font=self.f_norm)
        self.lst_dev.grid(row=3, column=0, sticky="nsew", padx=4)
        self.btn_new = tk.Button(self.side, text="+ Buat ruang", relief="flat", borderwidth=0,
                                 command=self.create_room, font=self.f_bold, cursor="hand2")
        self.btn_new.grid(row=4, column=0, sticky="ew", padx=6, pady=6)

        self.main = tk.Frame(r)
        self.main.grid(row=0, column=1, sticky="nsew")
        self.main.columnconfigure(0, weight=1)
        self.main.rowconfigure(1, weight=1)
        self.bar = tk.Frame(self.main)
        self.bar.grid(row=0, column=0, columnspan=2, sticky="ew")
        self.dot = tk.Label(self.bar, text="\u25cf", font=self.f_norm)
        self.dot.pack(side="left", padx=(8, 2), pady=4)
        self.lbl_state = tk.Label(self.bar, text="", font=self.f_small)
        self.lbl_state.pack(side="left")
        self.lbl_title = tk.Label(self.bar, text="Pilih atau buat ruang", font=self.f_bold)
        self.lbl_title.pack(side="right", padx=8)
        self.chat = tk.Text(self.main, state="disabled", wrap="word", borderwidth=0,
                            highlightthickness=0, font=self.f_norm, padx=8, pady=4)
        self.chat.grid(row=1, column=0, sticky="nsew")
        self.scroll = tk.Scrollbar(self.main, command=self.chat.yview)
        self.scroll.grid(row=1, column=1, sticky="ns")
        self.chat.config(yscrollcommand=self.scroll.set)
        self.inp = tk.Frame(self.main)
        self.inp.grid(row=2, column=0, columnspan=2, sticky="ew")
        self.inp.columnconfigure(0, weight=1)
        self.entry = tk.Entry(self.inp, relief="flat", font=self.f_norm)
        self.entry.grid(row=0, column=0, sticky="ew", padx=(8, 4), pady=6, ipady=4)
        self.entry.bind("<Return>", lambda e: self.send())
        self.btn_send = tk.Button(self.inp, text="Kirim", relief="flat", borderwidth=0,
                                  command=self.send, font=self.f_bold, cursor="hand2", padx=12)
        self.btn_send.grid(row=0, column=1, padx=(0, 8), pady=6, ipady=2)

    def apply_theme(self):
        t = THEMES[self.theme_name]
        self.t = t
        self.root.configure(bg=t["bg"])
        for w in (self.side, self.main, self.bar, self.inp):
            w.configure(bg=t["panel"] if w in (self.side, self.bar, self.inp) else t["bg"])
        for w in (self.lbl_rooms, self.lbl_dev, self.lbl_state):
            w.configure(bg=t["panel"], fg=t["muted"])
        self.lbl_title.configure(bg=t["panel"], fg=t["fg"])
        for lb in (self.lst_rooms, self.lst_dev):
            lb.configure(bg=t["panel"], fg=t["fg"], selectbackground=t["sel"],
                         selectforeground=t["fg"])
        self.chat.configure(bg=t["bg"], fg=t["fg"], insertbackground=t["fg"])
        self.chat.tag_configure("time", foreground=t["muted"], font=self.f_small)
        self.chat.tag_configure("name", foreground=t["accent"], font=self.f_bold)
        self.chat.tag_configure("me", foreground=t["fg"], font=self.f_bold)
        self.chat.tag_configure("sys", foreground=t["muted"], font=self.f_small)
        self.entry.configure(bg=t["entry"], fg=t["fg"], insertbackground=t["fg"])
        for b in (self.btn_new, self.btn_send):
            b.configure(bg=t["accent"], fg="#ffffff", activebackground=t["accent"],
                        activeforeground="#ffffff")
        self.scroll.configure(bg=t["panel"], troughcolor=t["bg"])

    def toggle_theme(self):
        self.theme_name = "light" if self.theme_name == "dark" else "dark"
        self.db.set_setting("theme", self.theme_name)
        self.apply_theme()
        self.set_state(self.state)

    def toggle_fullscreen(self, value=None):
        self.fullscreen = (not self.fullscreen) if value is None else value
        self.root.attributes("-fullscreen", self.fullscreen)

    # ---------- state ----------
    state = "idle"

    def set_state(self, st, extra=""):
        self.state = st
        color, text = STATE_STYLE.get(st, ("#e53935", st))
        if st.startswith("error:"):
            color, text = "#e53935", "Galat: " + st[6:]
        self.dot.configure(fg=color, bg=self.t["panel"])
        self.lbl_state.configure(text=text + (" \u00b7 " + extra if extra else ""))

    # ---------- rooms list ----------
    def _rooms_for_announce(self):
        h = self.host
        return [h.room_info()] if h else []

    def refresh_rooms(self):
        items, seen = [], set()
        if self.host:
            items.append(dict(room_id=self.host.room_id, name=self.host.room_name, kind="active"))
            seen.add(self.host.room_id)
        for d in self.listener.peers():
            for r in d["rooms"]:
                if r["room_id"] in seen:
                    continue
                seen.add(r["room_id"])
                kind = "active" if r["room_id"] == self.session_room else "online"
                items.append(dict(room_id=r["room_id"], name=r["room_name"], kind=kind,
                                  ip=d["ip"], port=r["tcp_port"], dev=d["device_name"]))
        for r in self.db.rooms():
            if r["room_id"] not in seen:
                items.append(dict(room_id=r["room_id"], name=r["name"], kind="saved", role=r["role"]))
        if self.session_room and self.client and self.session_room not in seen:
            items.insert(0, dict(room_id=self.session_room, name=self.client_room_name, kind="active"))
        self.items = items
        self.lst_rooms.delete(0, "end")
        mark = {"active": "\u25b6 ", "online": "\u25cf ", "saved": "\u25cb "}
        for it in items:
            n = self.unread.get(it["room_id"], 0)
            self.lst_rooms.insert("end", mark[it["kind"]] + it["name"] + (" (%d)" % n if n else ""))
            if it["room_id"] == self.current_room:
                self.lst_rooms.selection_set("end")
        self.lst_dev.delete(0, "end")
        for d in self.listener.peers():
            self.lst_dev.insert("end", "%s  %s" % (d["device_name"], d["ip"]))

    def _selected_item(self):
        sel = self.lst_rooms.curselection()
        return self.items[sel[0]] if sel else None

    def on_select_room(self, _e=None):
        it = self._selected_item()
        if it:
            self.show_room(it["room_id"], it["name"])

    def on_open_room(self, _e=None):
        it = self._selected_item()
        if not it:
            return
        if it["kind"] == "active":
            return
        if it["kind"] == "online":
            self.join_room(it)
        elif it.get("role") == "host":
            self.start_host(it["room_id"], it["name"])
        else:
            messagebox.showinfo("DomChat Lite", "Ruang ini sedang offline. Riwayat tetap bisa dibaca.")

    # ---------- chat view ----------
    def show_room(self, room_id, name):
        self.current_room = room_id
        self.unread.pop(room_id, None)
        self.lbl_title.configure(text=name)
        self.chat.configure(state="normal")
        self.chat.delete("1.0", "end")
        self.chat.configure(state="disabled")
        for row in self.db.history(room_id):
            self._append_row(row)
        self.chat.see("end")

    def _append_row(self, row):
        hhmm = time.strftime("%H:%M", time.localtime(row["ts"] / 1000))
        mine = bool(row["outgoing"])
        self.chat.configure(state="normal")
        self.chat.insert("end", hhmm + " ", "time")
        self.chat.insert("end", ("Saya" if mine else row["sender_name"]) + ": ",
                         "me" if mine else "name")
        self.chat.insert("end", row["body"] + (" \u23f3" if row["status"] == "pending" else "") + "\n")
        self.chat.configure(state="disabled")
        self.chat.see("end")

    def _sys_line(self, text):
        self.chat.configure(state="normal")
        self.chat.insert("end", text + "\n", "sys")
        self.chat.configure(state="disabled")
        self.chat.see("end")

    # ---------- sessions ----------
    client_room_name = ""

    def leave_session(self):
        c, h = self.client, self.host
        self.client = self.host = None
        self.session_room = None
        if c:
            self.pool.submit(c.stop)
        if h:
            self.pool.submit(h.stop)
        self.set_state("closed")
        self.refresh_rooms()

    def create_room(self):
        name = simpledialog.askstring("Buat ruang", "Nama ruang:", parent=self.root,
                                      initialvalue="Ruang " + self.user_name)
        if not name or not name.strip():
            return
        self.start_host(P.new_id(), name.strip()[:30])

    def start_host(self, room_id, name):
        self.leave_session()
        h = HostServer(self.device_id, self.user_name, room_id, name,
                       on_message=lambda m: self.q.put(("in", m)),
                       on_members=lambda ms: self.q.put(("members", ms)))
        try:
            h.start()
        except OSError as e:
            messagebox.showerror("DomChat Lite", "Gagal membuat ruang: %s" % e)
            return
        self.host, self.session_room = h, room_id
        self.db.upsert_room(room_id, name, "host")
        self.set_state("connected", "host")
        self.show_room(room_id, name)
        self.refresh_rooms()

    def join_room(self, it):
        self.leave_session()
        self.client_room_name = it["name"]
        self.session_room = it["room_id"]
        self.db.upsert_room(it["room_id"], it["name"], "joined")
        c = ClientConnection(self.device_id, self.user_name, it["ip"], it["port"], it["room_id"],
                             on_message=lambda m: self.q.put(("in", m)),
                             on_status=lambda s: self.q.put(("status", s)),
                             on_members=lambda ms: self.q.put(("members", ms)),
                             on_sent=lambda mid: self.q.put(("sent", mid)))
        self.client = c
        c.start()
        self.show_room(it["room_id"], it["name"])
        self.refresh_rooms()

    # ---------- send ----------
    def send(self):
        body = self.entry.get().strip()
        if not body:
            return
        if not self.session_room:
            self._sys_line("Belum ada ruang aktif. Buat ruang atau gabung (klik dua kali).")
            return
        self.entry.delete(0, "end")
        host, client = self.host, self.client
        room = self.session_room

        def work():
            try:
                if host:
                    self.q.put(("out", host.send_chat(body), True, room))
                elif client:
                    msg, sent = client.send_chat(body)
                    self.q.put(("out", msg, sent, room))
            except P.ProtocolError as e:
                self.q.put(("toast", e.message))
        self.pool.submit(work)

    def clear_history(self):
        if not self.current_room:
            return
        if messagebox.askyesno("Hapus riwayat", "Hapus semua riwayat ruang ini di perangkat ini?"):
            self.db.clear_history(self.current_room)
            it = next((i for i in self.items if i["room_id"] == self.current_room), None)
            self.show_room(self.current_room, it["name"] if it else "")

    def ask_name(self):
        n = simpledialog.askstring("Nama pengguna", "Nama yang tampil di chat:", parent=self.root,
                                   initialvalue=self.user_name)
        if n and n.strip():
            self.user_name = n.strip()[:24]
            self.db.set_setting("user_name", self.user_name)
            self.announcer.device_name = self.user_name

    # ---------- event pump ----------
    def _poll(self):
        try:
            while True:
                self._handle(self.q.get_nowait())
        except queue.Empty:
            pass
        self.root.after(100, self._poll)

    def _handle(self, ev):
        kind = ev[0]
        if kind == "disc":
            self.refresh_rooms()
        elif kind == "status":
            self.set_state(ev[1])
            if ev[1] == "connected":
                self.refresh_rooms()
        elif kind == "members":
            self.set_state(self.state if self.state != "idle" else "connected", "%d anggota" % len(ev[1]))
        elif kind == "in":
            m = ev[1]
            if self.db.save_message(m, outgoing=False, status="received"):
                if m["room_id"] == self.current_room:
                    self._append_row(self.db.history(m["room_id"], 1)[-1])
                else:
                    self.unread[m["room_id"]] = self.unread.get(m["room_id"], 0) + 1
                    self.refresh_rooms()
        elif kind == "out":
            m, sent, room = ev[1], ev[2], ev[3]
            self.db.save_message(m, outgoing=True, status="sent" if sent else "pending")
            if room == self.current_room:
                self._append_row(self.db.history(room, 1)[-1])
        elif kind == "sent":
            self.db.mark_sent(ev[1])
            if self.current_room:
                it = next((i for i in self.items if i["room_id"] == self.current_room), None)
                self.show_room(self.current_room, it["name"] if it else "")
        elif kind == "toast":
            self._sys_line(ev[1])

    def quit(self):
        try:
            self.leave_session()
            self.listener.stop()
            self.announcer.stop()
            self.pool.shutdown(wait=False)
        finally:
            self.root.destroy()


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()
