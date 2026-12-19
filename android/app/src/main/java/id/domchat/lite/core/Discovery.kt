package id.domchat.lite.core

import org.json.JSONObject
import java.io.IOException
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.SocketTimeoutException
import java.util.concurrent.ConcurrentHashMap
import kotlin.concurrent.thread

data class RoomInfo(val roomId: String, val roomName: String, val tcpPort: Int, val members: Int)
data class DiscoveredDevice(
    val deviceId: String, val deviceName: String, val ip: String,
    val rooms: List<RoomInfo>, val lastSeen: Long
)

/** Menyiarkan identitas perangkat + ruang yang di-host. targets: tambahkan alamat broadcast subnet Wi-Fi jika perlu. */
class Announcer(
    private val deviceId: String,
    private val deviceName: String,
    private val getRooms: () -> List<JSONObject>,
    private val port: Int = Protocol.DISCOVERY_PORT,
    private val intervalMs: Long = 2000,
    private val targets: List<String> = listOf("255.255.255.255")
) {
    @Volatile private var running = false
    private var sock: DatagramSocket? = null

    fun start() {
        running = true
        thread(isDaemon = true, name = "domchat-announcer") {
            val s = DatagramSocket().apply { broadcast = true }
            sock = s
            try {
                while (running) {
                    val rooms = org.json.JSONArray().also { a -> getRooms().forEach { a.put(it) } }
                    val data = Protocol.encode(Protocol.make("announce",
                        "device_id" to deviceId, "device_name" to deviceName, "rooms" to rooms))
                    for (t in targets) {
                        try {
                            s.send(DatagramPacket(data, data.size, InetAddress.getByName(t), port))
                        } catch (e: IOException) { }
                    }
                    Thread.sleep(intervalMs)
                }
            } catch (e: InterruptedException) {
            } finally { s.close() }
        }
    }

    fun stop() { running = false; sock?.close() }
}

/** Mendengar announce. Di Android, pegang WifiManager.MulticastLock selama listener aktif. */
class Listener(
    private val ownDeviceId: String,
    private val port: Int = Protocol.DISCOVERY_PORT,
    private val ttlMs: Long = 8000,
    private val onChange: (List<DiscoveredDevice>) -> Unit = {}
) {
    @Volatile private var running = false
    private var sock: DatagramSocket? = null
    private val peers = ConcurrentHashMap<String, DiscoveredDevice>()

    fun peers(): List<DiscoveredDevice> = peers.values.toList()

    fun start() {
    if (running) return
    running = true

    thread(isDaemon = true, name = "domchat-listener") {
        val listenPort = port.takeIf {
            it in 1..65535
        } ?: Protocol.DISCOVERY_PORT

        var s: DatagramSocket? = null

        try {
            s = DatagramSocket(null).apply {
                reuseAddress = true
                bind(InetSocketAddress(listenPort))
                soTimeout = 1000
            }

            sock = s

            val buf = ByteArray(8192)
            val pkt = DatagramPacket(buf, buf.size)

            while (running) {
                var changed = false

                try {
                    pkt.length = buf.size
                    s.receive(pkt)

                    changed = handle(
                        buf.copyOf(pkt.length),
                        pkt.address.hostAddress ?: ""
                    )
                } catch (e: SocketTimeoutException) {
                    // Lanjutkan pemeriksaan perangkat.
                } catch (e: IOException) {
                    if (!running) break
                }

                changed = prune() || changed

                if (changed) {
                    onChange(peers())
                }
            }
        } catch (e: Exception) {
            running = false
            e.printStackTrace()
        } finally {
            s?.close()
            sock = null
        }
    }
}

    private fun handle(data: ByteArray, ip: String): Boolean {
        val msg = try { Protocol.decode(data) } catch (e: ProtocolException) { return false }
        if (msg.getString("type") != "announce" || msg.getString("device_id") == ownDeviceId) return false
        val arr = msg.getJSONArray("rooms")
        val rooms = (0 until arr.length()).map {
            val r = arr.getJSONObject(it)
            RoomInfo(r.getString("room_id"), r.getString("room_name"), r.getInt("tcp_port"), r.getInt("members"))
        }
        val id = msg.getString("device_id")
        val entry = DiscoveredDevice(id, msg.getString("device_name"), ip, rooms, System.currentTimeMillis())
        val old = peers.put(id, entry)
        return old == null || old.ip != ip || old.deviceName != entry.deviceName || old.rooms != rooms
    }

    private fun prune(): Boolean {
        val now = System.currentTimeMillis()
        val dead = peers.filterValues { now - it.lastSeen > ttlMs }.keys
        dead.forEach { peers.remove(it) }
        return dead.isNotEmpty()
    }

    fun stop() { running = false; sock?.close() }
}
