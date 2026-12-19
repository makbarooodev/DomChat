package id.domchat.lite.core

import org.json.JSONException
import org.json.JSONObject
import java.nio.ByteBuffer
import java.nio.charset.CharacterCodingException
import java.nio.charset.CodingErrorAction
import java.util.UUID

class ProtocolException(val code: String, message: String) : Exception(message)

/** Protokol DomChat Lite v1. Harus identik dengan desktop/domchat/protocol.py. */
object Protocol {
    const val VERSION = 1
    const val DISCOVERY_PORT = 45454
    const val MAX_LINE_BYTES = 65536
    const val MAX_BODY_BYTES = 4096
    const val MAX_NAME_BYTES = 64
    const val MAX_ID_BYTES = 128

    private val REQUIRED: Map<String, List<String>> = mapOf(
        "announce" to listOf("device_id", "device_name", "rooms"),
        "join" to listOf("room_id", "sender_id", "sender_name"),
        "welcome" to listOf("room_id", "room_name", "host_id", "members"),
        "member_joined" to listOf("room_id", "sender_id", "sender_name"),
        "member_left" to listOf("room_id", "sender_id"),
        "chat" to listOf("room_id", "sender_id", "sender_name", "message_id", "body"),
        "leave" to listOf("room_id", "sender_id"),
        "ping" to listOf("sender_id"),
        "pong" to listOf("sender_id"),
        "error" to listOf("code", "message")
    )
    private val ID_KEYS = listOf("room_id", "sender_id", "message_id", "host_id", "device_id")
    private val NAME_KEYS = listOf("sender_name", "device_name", "room_name")

    fun newId(): String = UUID.randomUUID().toString().replace("-", "")
    fun nowMs(): Long = System.currentTimeMillis()

    fun make(type: String, vararg fields: Pair<String, Any?>): JSONObject {
        val o = JSONObject()
        o.put("v", VERSION)
        o.put("type", type)
        o.put("timestamp", nowMs())
        for ((k, v) in fields) o.put(k, v)
        return o
    }

    fun makeChat(roomId: String, senderId: String, senderName: String, body: String): JSONObject =
        make("chat", "room_id" to roomId, "sender_id" to senderId, "sender_name" to senderName,
            "message_id" to newId(), "body" to body)

    fun encode(msg: JSONObject): ByteArray = (msg.toString() + "\n").toByteArray(Charsets.UTF_8)

    private fun isInt(v: Any?) = v is Number && v !is Double && v !is Float

    private fun str(m: JSONObject, key: String, maxBytes: Int, allowEmpty: Boolean = false) {
        val v = m.opt(key)
        if (v !is String) throw ProtocolException("bad_field", "$key harus string")
        val n = v.toByteArray(Charsets.UTF_8).size
        if ((n == 0 && !allowEmpty) || n > maxBytes)
            throw ProtocolException("bad_field", "$key kosong atau terlalu panjang")
    }

    fun validate(m: JSONObject) {
        val ver = m.opt("v")
        if (!isInt(ver) || (ver as Number).toInt() != VERSION)
            throw ProtocolException("bad_version", "versi protokol tidak didukung")
        val t = m.opt("type") as? String
        val required = REQUIRED[t] ?: throw ProtocolException("bad_type", "tipe pesan tidak dikenal")
        val ts = m.opt("timestamp")
        if (!isInt(ts) || (ts as Number).toLong() < 0)
            throw ProtocolException("bad_field", "timestamp harus integer")
        for (k in required) if (!m.has(k)) throw ProtocolException("missing_field", "field $k wajib ada")
        for (k in ID_KEYS) if (m.has(k)) str(m, k, MAX_ID_BYTES)
        for (k in NAME_KEYS) if (m.has(k)) str(m, k, MAX_NAME_BYTES)
        when (t) {
            "chat" -> str(m, "body", MAX_BODY_BYTES)
            "error" -> { str(m, "code", MAX_ID_BYTES); str(m, "message", MAX_BODY_BYTES, true) }
            "welcome" -> {
                val arr = m.optJSONArray("members") ?: throw ProtocolException("bad_field", "members harus list")
                for (i in 0 until arr.length()) {
                    val o = arr.optJSONObject(i) ?: throw ProtocolException("bad_field", "member tidak valid")
                    str(o, "sender_id", MAX_ID_BYTES); str(o, "sender_name", MAX_NAME_BYTES)
                }
            }
            "announce" -> {
                val arr = m.optJSONArray("rooms") ?: throw ProtocolException("bad_field", "rooms harus list")
                for (i in 0 until arr.length()) {
                    val r = arr.optJSONObject(i) ?: throw ProtocolException("bad_field", "room tidak valid")
                    str(r, "room_id", MAX_ID_BYTES); str(r, "room_name", MAX_NAME_BYTES)
                    val p = r.opt("tcp_port")
                    if (!isInt(p) || (p as Number).toInt() !in 1..65535)
                        throw ProtocolException("bad_field", "tcp_port tidak valid")
                    if (!isInt(r.opt("members"))) throw ProtocolException("bad_field", "members harus integer")
                }
            }
        }
    }

    fun decode(data: ByteArray): JSONObject {
        if (data.size > MAX_LINE_BYTES) throw ProtocolException("too_large", "pesan terlalu besar")
        val text = try {
            Charsets.UTF_8.newDecoder()
                .onMalformedInput(CodingErrorAction.REPORT)
                .onUnmappableCharacter(CodingErrorAction.REPORT)
                .decode(ByteBuffer.wrap(data)).toString()
        } catch (e: CharacterCodingException) {
            throw ProtocolException("bad_json", "bukan UTF-8 yang valid")
        }
        val obj = try { JSONObject(text.trim()) } catch (e: JSONException) {
            throw ProtocolException("bad_json", "bukan JSON yang valid")
        }
        validate(obj)
        return obj
    }
}
