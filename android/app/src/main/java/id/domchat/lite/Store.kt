package id.domchat.lite

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import org.json.JSONObject

data class SavedRoom(val roomId: String, val name: String, val role: String)
data class ChatRow(
    val messageId: String, val senderName: String, val body: String,
    val ts: Long, val status: String, val outgoing: Boolean
)

/** Penyimpanan lokal SQLite (skema sama dengan versi Debian). */
class Store(ctx: Context) : SQLiteOpenHelper(ctx, "domchat.db", null, 1) {
    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL("CREATE TABLE settings (k TEXT PRIMARY KEY, v TEXT NOT NULL)")
        db.execSQL(
            "CREATE TABLE rooms (room_id TEXT PRIMARY KEY, name TEXT NOT NULL, " +
                "role TEXT NOT NULL, last_used INTEGER NOT NULL)"
        )
        db.execSQL(
            "CREATE TABLE messages (message_id TEXT PRIMARY KEY, room_id TEXT NOT NULL, " +
                "sender_id TEXT NOT NULL, sender_name TEXT NOT NULL, body TEXT NOT NULL, " +
                "ts INTEGER NOT NULL, status TEXT NOT NULL, outgoing INTEGER NOT NULL)"
        )
        db.execSQL("CREATE INDEX idx_msg_room ON messages(room_id, ts)")
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) {}

    fun getSetting(key: String, def: String?): String? {
        readableDatabase.rawQuery("SELECT v FROM settings WHERE k=?", arrayOf(key)).use { c ->
            return if (c.moveToFirst()) c.getString(0) else def
        }
    }

    fun setSetting(key: String, value: String) {
        val cv = ContentValues().apply { put("k", key); put("v", value) }
        writableDatabase.insertWithOnConflict("settings", null, cv, SQLiteDatabase.CONFLICT_REPLACE)
    }

    fun upsertRoom(roomId: String, name: String, role: String) {
        val cv = ContentValues().apply {
            put("room_id", roomId); put("name", name); put("role", role)
            put("last_used", System.currentTimeMillis() / 1000)
        }
        writableDatabase.insertWithOnConflict("rooms", null, cv, SQLiteDatabase.CONFLICT_REPLACE)
    }

    fun rooms(): List<SavedRoom> {
        val out = ArrayList<SavedRoom>()
        readableDatabase.rawQuery("SELECT room_id, name, role FROM rooms ORDER BY last_used DESC", null).use { c ->
            while (c.moveToNext()) out.add(SavedRoom(c.getString(0), c.getString(1), c.getString(2)))
        }
        return out
    }

    /** true jika pesan baru, false jika message_id sudah ada (duplikat). */
    fun saveMessage(m: JSONObject, outgoing: Boolean, status: String): Boolean {
        val cv = ContentValues().apply {
            put("message_id", m.getString("message_id"))
            put("room_id", m.getString("room_id"))
            put("sender_id", m.getString("sender_id"))
            put("sender_name", m.getString("sender_name"))
            put("body", m.getString("body"))
            put("ts", m.getLong("timestamp"))
            put("status", status)
            put("outgoing", if (outgoing) 1 else 0)
        }
        return writableDatabase.insertWithOnConflict("messages", null, cv, SQLiteDatabase.CONFLICT_IGNORE) != -1L
    }

    fun history(roomId: String, limit: Int = 500): List<ChatRow> {
        val out = ArrayList<ChatRow>()
        val sql = "SELECT message_id, sender_name, body, ts, status, outgoing FROM " +
            "(SELECT rowid AS rid, * FROM messages WHERE room_id=? ORDER BY ts DESC, rowid DESC LIMIT $limit) " +
            "ORDER BY ts ASC, rid ASC"
        readableDatabase.rawQuery(sql, arrayOf(roomId)).use { c ->
            while (c.moveToNext()) {
                out.add(ChatRow(c.getString(0), c.getString(1), c.getString(2), c.getLong(3), c.getString(4), c.getInt(5) == 1))
            }
        }
        return out
    }

    fun markSent(messageId: String) {
        val cv = ContentValues().apply { put("status", "sent") }
        writableDatabase.update("messages", cv, "message_id=?", arrayOf(messageId))
    }

    fun clearHistory(roomId: String) {
        writableDatabase.delete("messages", "room_id=?", arrayOf(roomId))
    }
}
