package id.domchat.lite.core

import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedInputStream
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.io.InputStream
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.net.Socket
import java.util.concurrent.ConcurrentLinkedDeque
import kotlin.concurrent.thread

data class Member(val id: String, val name: String)

const val HOST_IDLE_TIMEOUT_MS = 45_000
const val CLIENT_READ_TIMEOUT_MS = 30_000
const val PING_INTERVAL_MS = 10_000L
const val MAX_BACKOFF_MS = 15_000L

/** Cache message_id terbatas untuk mencegah pesan ganda. */
class SeenCache(private val max: Int = 2000) {
    private val map = LinkedHashMap<String, Boolean>()
    @Synchronized fun add(key: String): Boolean {
        if (map.containsKey(key)) return false
        map[key] = true
        if (map.size > max) map.remove(map.keys.first())
        return true
    }
}

internal class Peer(val socket: Socket) {
    private val out = socket.getOutputStream()
    @Volatile var deviceId: String? = null
    @Volatile var name: String = ""

    fun send(msg: JSONObject): Boolean = try {
        synchronized(out) { out.write(Protocol.encode(msg)); out.flush() }
        true
    } catch (e: IOException) { close(); false }

    fun close() { try { socket.close() } catch (e: IOException) { } }
}

/** Membaca satu baris (tanpa \n). null = koneksi ditutup. Melempar ProtocolException jika terlalu panjang. */
internal fun readLine(input: InputStream): ByteArray? {
    val buf = ByteArrayOutputStream()
    while (true) {
        val b = input.read()
        if (b == -1) return null
        if (b == '\n'.code) return buf.toByteArray()
        buf.write(b)
        if (buf.size() > Protocol.MAX_LINE_BYTES) throw ProtocolException("too_large", "baris terlalu panjang")
    }
}

private fun err(code: String, message: String) = Protocol.make("error", "code" to code, "message" to message)

class HostServer(
    private val deviceId: String,
    private val deviceName: String,
    val roomId: String,
    val roomName: String,
    private val requestedPort: Int = 0,
    private val onMessage: (JSONObject) -> Unit = {},
    private val onMembers: (List<Member>) -> Unit = {},
    private val maxMembers: Int = 32
) {
    private val peers = LinkedHashMap<String, Peer>()   // dijaga synchronized(peers)
    private val seen = SeenCache()
    @Volatile private var running = false
    private var server: ServerSocket? = null
    val port: Int get() = server?.localPort ?: 0

    fun start() {
        server = ServerSocket().apply { reuseAddress = true; bind(InetSocketAddress(requestedPort)) }
        running = true
        thread(isDaemon = true, name = "domchat-accept") {
            while (running) {
                val sock = try { server!!.accept() } catch (e: IOException) { break }
                sock.tcpNoDelay = true
                thread(isDaemon = true, name = "domchat-peer") { serve(Peer(sock)) }
            }
        }
    }

    fun stop() {
        running = false
        try { server?.close() } catch (e: IOException) { }
        synchronized(peers) { peers.values.toList() }.forEach { it.close() }
    }

    fun roomInfo(): JSONObject = JSONObject()
        .put("room_id", roomId).put("room_name", roomName)
        .put("tcp_port", port).put("members", synchronized(peers) { peers.size } + 1)

    fun members(): List<Member> =
        listOf(Member(deviceId, deviceName)) +
            synchronized(peers) { peers.values.map { Member(it.deviceId!!, it.name) } }

    fun sendChat(body: String): JSONObject {
        val msg = Protocol.makeChat(roomId, deviceId, deviceName, body)
        Protocol.validate(msg)
        seen.add(msg.getString("message_id"))
        broadcast(msg, null)
        return msg
    }

    private fun serve(peer: Peer) {
        var joined = false
        try {
            peer.socket.soTimeout = HOST_IDLE_TIMEOUT_MS
            val input = BufferedInputStream(peer.socket.getInputStream())
            while (running) {
                var line: ByteArray? = null
                try { line = readLine(input) } catch (e: ProtocolException) {
                    peer.send(err(e.code, e.message ?: "")); break
                }
                if (line == null) break
                val msg = try { Protocol.decode(line) } catch (e: ProtocolException) {
                    peer.send(err(e.code, e.message ?: ""))
                    if (!joined) break else continue
                }
                val t = msg.getString("type")
                if (!joined) {
                    if (t != "join") { peer.send(err("not_joined", "kirim join dahulu")); break }
                    if (msg.getString("room_id") != roomId) { peer.send(err("room_mismatch", "ruang tidak ditemukan")); break }
                    if (!register(peer, msg)) break
                    joined = true
                } else when (t) {
                    "chat" -> onChat(peer, msg)
                    "ping" -> peer.send(Protocol.make("pong", "sender_id" to deviceId))
                    "leave" -> break
                    else -> peer.send(err("unexpected_type", "tipe tidak diharapkan: $t"))
                }
            }
        } catch (e: IOException) {
        } finally {
            if (joined) unregister(peer)
            peer.close()
        }
    }

    private fun register(peer: Peer, msg: JSONObject): Boolean {
        val sid = msg.getString("sender_id")
        if (sid == deviceId) { peer.send(err("id_conflict", "device_id sama dengan host")); return false }
        var old: Peer? = null
        val full: Boolean
        synchronized(peers) {
            full = !peers.containsKey(sid) && peers.size + 1 >= maxMembers
            if (!full) {
                old = peers[sid]
                peer.deviceId = sid
                peer.name = msg.getString("sender_name")
                peers[sid] = peer
            }
        }
        if (full) { peer.send(err("room_full", "ruang penuh")); return false }
        old?.close()
        val arr = JSONArray()
        members().forEach { arr.put(JSONObject().put("sender_id", it.id).put("sender_name", it.name)) }
        peer.send(Protocol.make("welcome", "room_id" to roomId, "room_name" to roomName,
            "host_id" to deviceId, "members" to arr))
        broadcast(Protocol.make("member_joined", "room_id" to roomId, "sender_id" to sid,
            "sender_name" to peer.name), peer)
        onMembers(members())
        return true
    }

    private fun unregister(peer: Peer) {
        val id = peer.deviceId ?: return
        val removed = synchronized(peers) {
            if (peers[id] === peer) { peers.remove(id); true } else false
        }
        if (removed) {
            broadcast(Protocol.make("member_left", "room_id" to roomId, "sender_id" to peer.deviceId), peer)
            onMembers(members())
        }
    }

    private fun onChat(peer: Peer, msg: JSONObject) {
        if (msg.getString("room_id") != roomId) { peer.send(err("room_mismatch", "room_id salah")); return }
        if (msg.getString("sender_id") != peer.deviceId) {
            peer.send(err("spoofed_sender", "sender_id tidak cocok dengan identitas koneksi")); return
        }
        msg.put("sender_name", peer.name)
        if (!seen.add(msg.getString("message_id"))) return
        broadcast(msg, peer)
        onMessage(msg)
    }

    private fun broadcast(msg: JSONObject, exclude: Peer?) {
        val targets = synchronized(peers) { peers.values.filter { it !== exclude } }
        targets.forEach { it.send(msg) }
    }
}

class ClientConnection(
    private val deviceId: String,
    private val deviceName: String,
    private val host: String,
    private val port: Int,
    private val roomId: String,
    private val onMessage: (JSONObject) -> Unit = {},
    private val onStatus: (String) -> Unit = {},
    private val onMembers: (List<Member>) -> Unit = {},
    private val onSent: (String) -> Unit = {}
) {
    @Volatile var state = "idle"
        private set
    @Volatile private var peer: Peer? = null
    private val stopFlag = java.util.concurrent.atomic.AtomicBoolean(false)
    private val seen = SeenCache()
    private val outbox = ConcurrentLinkedDeque<JSONObject>()
    @Volatile private var members: List<Member> = emptyList()
    @Suppress("PLATFORM_CLASS_MAPPED_TO_KOTLIN")
    private val sleeper = java.lang.Object()

    fun members(): List<Member> = members

    fun start() {
        thread(isDaemon = true, name = "domchat-client") { loop() }
        thread(isDaemon = true, name = "domchat-ping") {
            while (!stopFlag.get()) {
                pause(PING_INTERVAL_MS)
                val p = peer
                if (p != null && state == "connected") p.send(Protocol.make("ping", "sender_id" to deviceId))
            }
        }
    }

    fun stop() {
        stopFlag.set(true)
        peer?.let { it.send(Protocol.make("leave", "room_id" to roomId, "sender_id" to deviceId)); it.close() }
        synchronized(sleeper) { sleeper.notifyAll() }
    }

    /** Mengembalikan (pesan, terkirim). Jika offline, masuk outbox dan dikirim saat tersambung lagi. */
    fun sendChat(body: String): Pair<JSONObject, Boolean> {
        val msg = Protocol.makeChat(roomId, deviceId, deviceName, body)
        Protocol.validate(msg)
        seen.add(msg.getString("message_id"))
        val p = if (state == "connected") peer else null
        val sent = p?.send(msg) == true
        if (!sent) { outbox.addLast(msg); while (outbox.size > 100) outbox.pollFirst() }
        return msg to sent
    }

    private fun pause(ms: Long) = synchronized(sleeper) {
        if (!stopFlag.get()) try { sleeper.wait(ms) } catch (e: InterruptedException) { }
    }

    private fun setState(s: String) { state = s; onStatus(s) }

    private fun loop() {
        var attempt = 0
        while (!stopFlag.get()) {
            setState(if (attempt == 0) "connecting" else "reconnecting")
            var sock: Socket? = null
            try {
                sock = Socket().apply {
                    connect(InetSocketAddress(host, port), 5000)
                    soTimeout = CLIENT_READ_TIMEOUT_MS
                    tcpNoDelay = true
                }
                val p = Peer(sock)
                peer = p
                p.send(Protocol.make("join", "room_id" to roomId, "sender_id" to deviceId, "sender_name" to deviceName))
                val input = BufferedInputStream(sock.getInputStream())
                while (!stopFlag.get()) {
                    val line: ByteArray? = try { readLine(input) } catch (e: ProtocolException) { null }
                    if (line == null) break
                    val msg = try { Protocol.decode(line) } catch (e: ProtocolException) { continue }
                    if (handle(msg)) attempt = 0
                }
            } catch (e: IOException) {
            } finally {
                peer = null
                try { sock?.close() } catch (e: IOException) { }
            }
            if (stopFlag.get()) break
            setState("disconnected")
            attempt++
            pause(minOf(1000L shl minOf(attempt - 1, 4), MAX_BACKOFF_MS))
        }
        setState("closed")
    }

    private fun handle(msg: JSONObject): Boolean {
        when (msg.getString("type")) {
            "welcome" -> {
                val arr = msg.getJSONArray("members")
                members = (0 until arr.length()).map { arr.getJSONObject(it).let { o -> Member(o.getString("sender_id"), o.getString("sender_name")) } }
                setState("connected")
                flushOutbox()
                onMembers(members)
                return true
            }
            "member_joined" -> {
                val id = msg.getString("sender_id")
                members = members.filter { it.id != id } + Member(id, msg.getString("sender_name"))
                onMembers(members)
            }
            "member_left" -> {
                val id = msg.getString("sender_id")
                members = members.filter { it.id != id }
                onMembers(members)
            }
            "chat" -> if (seen.add(msg.getString("message_id"))) onMessage(msg)
            "error" -> onStatus("error:" + msg.getString("code"))
        }
        return false
    }

    private fun flushOutbox() {
        val p = peer ?: return
        while (true) {
            val m = outbox.pollFirst() ?: break
            if (!p.send(m)) { outbox.addFirst(m); break }
            onSent(m.getString("message_id"))
        }
    }
}
