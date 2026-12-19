package id.domchat.lite

import android.content.Context
import android.net.wifi.WifiManager
import android.os.Handler
import android.os.Looper
import id.domchat.lite.core.Announcer
import id.domchat.lite.core.ClientConnection
import id.domchat.lite.core.DiscoveredDevice
import id.domchat.lite.core.HostServer
import id.domchat.lite.core.Listener
import id.domchat.lite.core.Protocol
import id.domchat.lite.core.ProtocolException
import id.domchat.lite.core.RoomInfo
import org.json.JSONObject
import java.io.IOException
import java.util.concurrent.Executors
import kotlin.concurrent.thread

data class RoomItem(
    val roomId: String, val name: String, val kind: String, val role: String,
    val device: DiscoveredDevice?, val room: RoomInfo?
)

/** Pusat logika aplikasi: discovery, sesi host/client, penyimpanan. Hidup selama proses hidup. */
object ChatEngine {
    interface Ui {
        fun onRoomsChanged()
        fun onMessage(roomId: String)
        fun onState(state: String, members: Int)
    }

    lateinit var store: Store
        private set
    lateinit var deviceId: String
        private set
    @Volatile var userName = "Android"
        private set
    @Volatile var ui: Ui? = null
    @Volatile var viewingRoom: String? = null
    @Volatile var sessionRoomId: String? = null
        private set
    @Volatile var state = "closed"
        private set
    @Volatile var memberCount = 0
        private set

    private lateinit var app: Context
    private val main = Handler(Looper.getMainLooper())
    private val sender = Executors.newSingleThreadExecutor()
    private val unread = HashMap<String, Int>()
    private var started = false
    private var listener: Listener? = null
    private var announcer: Announcer? = null
    private var lock: WifiManager.MulticastLock? = null
    @Volatile private var host: HostServer? = null
    @Volatile private var client: ClientConnection? = null

    @Synchronized
    fun init(ctx: Context) {
        if (started) return
        app = ctx.applicationContext
        if (!::store.isInitialized) {
            store = Store(app)
            deviceId = store.getSetting("device_id", null)
                ?: Protocol.newId().also { store.setSetting("device_id", it) }
            userName = store.getSetting("user_name", "Android") ?: "Android"
        }
        val wifi = app.getSystemService(Context.WIFI_SERVICE) as WifiManager
        lock = wifi.createMulticastLock("domchat").apply { setReferenceCounted(false); acquire() }
        listener = Listener(deviceId, onChange = { postRooms() }).also { it.start() }
        startAnnouncer()
        started = true
    }

    /** Hentikan discovery bila tidak ada sesi aktif (dipanggil saat Activity benar-benar ditutup). */
    @Synchronized
    fun stopIfIdle() {
        if (!started || sessionRoomId != null) return
        listener?.stop(); announcer?.stop()
        try { lock?.release() } catch (e: Exception) { }
        started = false
    }

    @Suppress("DEPRECATION")
    private fun broadcastTargets(): List<String> {
        val t = mutableListOf("255.255.255.255")
        try {
            val wifi = app.getSystemService(Context.WIFI_SERVICE) as WifiManager
            val d = wifi.dhcpInfo
            if (d != null && d.ipAddress != 0) {
                val b = (d.ipAddress and d.netmask) or d.netmask.inv()
                t += "${b and 0xff}.${(b shr 8) and 0xff}.${(b shr 16) and 0xff}.${(b shr 24) and 0xff}"
            }
        } catch (e: Exception) { }
        return t
    }

    private fun startAnnouncer() {
        announcer?.stop()
        announcer = Announcer(deviceId, userName, { host?.let { listOf(it.roomInfo()) } ?: emptyList() },
            targets = broadcastTargets()).also { it.start() }
    }

    fun setUserName(n: String) {
        userName = n
        store.setSetting("user_name", n)
        thread { startAnnouncer() }
    }

    fun devices(): List<DiscoveredDevice> = listener?.peers() ?: emptyList()

    fun roomItems(): List<RoomItem> {
        val items = ArrayList<RoomItem>()
        val seen = HashSet<String>()
        host?.let { items.add(RoomItem(it.roomId, it.roomName, "active", "host", null, null)); seen.add(it.roomId) }
        for (d in devices()) for (r in d.rooms) {
            if (!seen.add(r.roomId)) continue
            val kind = if (r.roomId == sessionRoomId) "active" else "online"
            items.add(RoomItem(r.roomId, r.roomName, kind, "joined", d, r))
        }
        for (s in store.rooms()) {
            if (!seen.add(s.roomId)) continue
            items.add(RoomItem(s.roomId, s.name, if (s.roomId == sessionRoomId) "active" else "saved", s.role, null, null))
        }
        return items
    }

    fun unreadFor(roomId: String): Int = synchronized(unread) { unread[roomId] ?: 0 }
    fun clearUnread(roomId: String) { synchronized(unread) { unread.remove(roomId) } }

    // ---- sesi ----
    fun startHost(roomId: String, name: String, onError: (String) -> Unit) {
        leave()
        ChatService.start(app)
        sessionRoomId = roomId
        state = "connecting"
        memberCount = 1
        thread {
            val h = HostServer(deviceId, userName, roomId, name,
                onMessage = { onIncoming(it) },
                onMembers = { ms -> memberCount = ms.size; state = "connected"; postState() })
            try {
                h.start()
            } catch (e: IOException) {
                sessionRoomId = null; state = "closed"
                ChatService.stop(app)
                main.post { onError(e.message ?: "Gagal membuat ruang"); ui?.onState(state, 0); ui?.onRoomsChanged() }
                return@thread
            }
            host = h
            store.upsertRoom(roomId, name, "host")
            state = "connected"
            postState(); postRooms()
        }
        postState()
    }

    fun join(d: DiscoveredDevice, r: RoomInfo) {
        leave()
        ChatService.start(app)
        sessionRoomId = r.roomId
        state = "connecting"
        memberCount = 0
        store.upsertRoom(r.roomId, r.roomName, "joined")
        val c = ClientConnection(deviceId, userName, d.ip, r.tcpPort, r.roomId,
            onMessage = { onIncoming(it) },
            onStatus = { s -> if (!s.startsWith("error:")) state = s else state = "disconnected"; postState() },
            onMembers = { ms -> memberCount = ms.size; postState() },
            onSent = { id -> store.markSent(id); val room = sessionRoomId; if (room != null) main.post { ui?.onMessage(room) } })
        client = c
        c.start()
        postState(); postRooms()
    }

    fun leave() {
        val c = client
        val h = host
        client = null; host = null; sessionRoomId = null
        state = "closed"; memberCount = 0
        if (c != null || h != null) {
            thread { c?.stop(); h?.stop() }
            ChatService.stop(app)
        }
        postState(); postRooms()
    }

    fun send(text: String, onError: (String) -> Unit) {
        val h = host
        val c = client
        val room = sessionRoomId
        if (room == null || (h == null && c == null)) { onError("Belum tersambung ke ruang"); return }
        sender.execute {
            try {
                if (h != null) {
                    store.saveMessage(h.sendChat(text), true, "sent")
                } else if (c != null) {
                    val (m, sent) = c.sendChat(text)
                    store.saveMessage(m, true, if (sent) "sent" else "pending")
                }
                main.post { ui?.onMessage(room) }
            } catch (e: ProtocolException) {
                main.post { onError(e.message ?: "Pesan tidak valid") }
            }
        }
    }

    private fun onIncoming(m: JSONObject) {
        if (!store.saveMessage(m, false, "received")) return
        val room = m.getString("room_id")
        if (viewingRoom != room || ui == null) synchronized(unread) { unread[room] = (unread[room] ?: 0) + 1 }
        main.post { ui?.onMessage(room); ui?.onRoomsChanged() }
    }

    private fun postState() { val s = state; val n = memberCount; main.post { ui?.onState(s, n) } }
    private fun postRooms() { main.post { ui?.onRoomsChanged() } }
}
