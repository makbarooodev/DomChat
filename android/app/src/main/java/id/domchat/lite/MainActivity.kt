package id.domchat.lite

import android.Manifest
import android.app.Activity
import android.app.AlertDialog
import android.content.pm.PackageManager
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.os.Build
import android.os.Bundle
import android.text.InputFilter
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import id.domchat.lite.core.Protocol
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

internal class Palette(
    val bg: Int, val surface: Int, val text: Int, val muted: Int, val accent: Int, val onAccent: Int
)

private val DARK = Palette(
    0xFF0D0D0D.toInt(), 0xFF1A1A1A.toInt(), 0xFFF2F2F2.toInt(),
    0xFF8A8A8A.toInt(), 0xFFE53935.toInt(), 0xFFFFFFFF.toInt()
)
private val LIGHT = Palette(
    0xFFFAFAFA.toInt(), 0xFFEDEDED.toInt(), 0xFF111111.toInt(),
    0xFF6B6B6B.toInt(), 0xFFE53935.toInt(), 0xFFFFFFFF.toInt()
)

class MainActivity : Activity(), ChatEngine.Ui {
    private lateinit var c: Palette
    private lateinit var tf: Typeface
    private lateinit var tfBold: Typeface
    private var screen = "home"
    private var chatRoomId = ""
    private var chatRoomName = ""

    // referensi view aktif
    private var roomsBox: LinearLayout? = null
    private var devicesView: TextView? = null
    private var msgList: LinearLayout? = null
    private var msgScroll: ScrollView? = null
    private var stateDot: TextView? = null
    private var stateText: TextView? = null
    private var input: EditText? = null
    private var sendBtn: TextView? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        ChatEngine.init(this)
        loadFonts()
        applyPalette()
        if (Build.VERSION.SDK_INT >= 33 &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 1)
        }
        showHome()
    }

    override fun onResume() {
        super.onResume()
        ChatEngine.ui = this
        if (screen == "chat") ChatEngine.viewingRoom = chatRoomId
        refreshCurrent()
    }

    override fun onPause() {
        super.onPause()
        if (ChatEngine.ui === this) ChatEngine.ui = null
        ChatEngine.viewingRoom = null
    }

    override fun onDestroy() {
        super.onDestroy()
        if (isFinishing) ChatEngine.stopIfIdle()
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        if (screen == "chat") showHome() else super.onBackPressed()
    }

    // ---------- tema & font ----------
    private fun loadFonts() {
        try {
            tf = Typeface.createFromAsset(assets, "fonts/Montserrat-Regular.ttf")
            tfBold = try {
                Typeface.createFromAsset(assets, "fonts/Montserrat-Bold.ttf")
            } catch (e: Exception) { Typeface.create(tf, Typeface.BOLD) }
        } catch (e: Exception) {
            tf = Typeface.SANS_SERIF
            tfBold = Typeface.create(Typeface.SANS_SERIF, Typeface.BOLD)
        }
    }

    @Suppress("DEPRECATION")
    private fun applyPalette() {
        val light = ChatEngine.store.getSetting("theme", "dark") == "light"
        c = if (light) LIGHT else DARK
        window.statusBarColor = c.bg
        window.navigationBarColor = c.bg
        window.decorView.systemUiVisibility =
            if (light) View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR else 0
    }

    private fun toggleTheme() {
        val light = ChatEngine.store.getSetting("theme", "dark") == "light"
        ChatEngine.store.setSetting("theme", if (light) "dark" else "light")
        applyPalette()
        if (screen == "chat") showChat(chatRoomId, chatRoomName) else showHome()
    }

    // ---------- helper view ----------
    private fun dp(n: Int) = (n * resources.displayMetrics.density).toInt()

    private fun rounded(color: Int, r: Int) = GradientDrawable().apply {
        setColor(color); cornerRadius = dp(r).toFloat()
    }

    private fun label(text: String, size: Float, color: Int, bold: Boolean = false) = TextView(this).apply {
        this.text = text; textSize = size; setTextColor(color)
        typeface = if (bold) tfBold else tf
    }

    private fun chip(text: String, filled: Boolean = false, onClick: () -> Unit) = TextView(this).apply {
        this.text = text
        textSize = 13f
        typeface = tfBold
        gravity = Gravity.CENTER
        setTextColor(if (filled) c.onAccent else c.text)
        background = rounded(if (filled) c.accent else c.surface, 10)
        setPadding(dp(14), dp(10), dp(14), dp(10))
        setOnClickListener { onClick() }
    }

    private fun column(): LinearLayout = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        setBackgroundColor(c.bg)
        setPadding(dp(16), dp(12), dp(16), dp(12))
    }

    private fun lp(w: Int, h: Int, weight: Float = 0f) = LinearLayout.LayoutParams(w, h, weight)

    private fun toast(msg: String) = Toast.makeText(this, msg, Toast.LENGTH_SHORT).show()

    // ---------- layar beranda ----------
    private fun showHome() {
        screen = "home"
        ChatEngine.viewingRoom = null
        val root = column()
        val header = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
        header.addView(label("DomChat Lite", 22f, c.text, true), lp(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        header.addView(chip("Tema") { toggleTheme() })
        root.addView(header)

        val nameRow = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
        nameRow.setPadding(0, dp(10), 0, dp(10))
        nameRow.addView(label("Nama: ${ChatEngine.userName}", 14f, c.muted), lp(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        nameRow.addView(chip("Ubah") { askName() })
        root.addView(nameRow)

        root.addView(chip("+ Buat ruang", true) { askCreateRoom() },
            lp(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT))

        val lbl = label("RUANG", 11f, c.muted, true)
        lbl.setPadding(0, dp(16), 0, dp(6))
        root.addView(lbl)

        val box = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        roomsBox = box
        root.addView(ScrollView(this).apply { addView(box) }, lp(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f))

        val dev = label("", 12f, c.muted)
        dev.setPadding(0, dp(8), 0, 0)
        devicesView = dev
        root.addView(dev)

        setContentView(root)
        renderRooms()
    }

    private fun renderRooms() {
        val box = roomsBox ?: return
        box.removeAllViews()
        val items = ChatEngine.roomItems()
        if (items.isEmpty()) {
            val empty = label("Belum ada ruang.\nPastikan perangkat lain berada di Wi-Fi yang sama, atau buat ruang baru.", 13f, c.muted)
            box.addView(empty)
        }
        for (item in items) {
            val marker = when (item.kind) { "active" -> "\u25b6 "; "online" -> "\u25cf "; else -> "\u25cb " }
            val n = ChatEngine.unreadFor(item.roomId)
            val sub = when (item.kind) {
                "active" -> "Aktif"
                "online" -> "Di jaringan \u00b7 ${item.device?.deviceName ?: ""}"
                else -> if (item.role == "host") "Tersimpan \u00b7 ruang milik saya" else "Tersimpan \u00b7 offline"
            }
            val card = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                background = rounded(c.surface, 12)
                setPadding(dp(14), dp(12), dp(14), dp(12))
                setOnClickListener { openRoom(item) }
            }
            card.addView(label(marker + item.name + (if (n > 0) "  ($n)" else ""), 16f, c.text, true))
            card.addView(label(sub, 12f, c.muted))
            val params = lp(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
            params.bottomMargin = dp(8)
            box.addView(card, params)
        }
        val devs = ChatEngine.devices()
        devicesView?.text = if (devs.isEmpty()) "Perangkat terdeteksi: -"
        else "Perangkat: " + devs.joinToString(", ") { "${it.deviceName} (${it.ip})" }
    }

    private fun openRoom(it: RoomItem) {
        when (it.kind) {
            "active" -> showChat(it.roomId, it.name)
            "online" -> {
                val d = it.device; val r = it.room
                if (d != null && r != null) ChatEngine.join(d, r)
                showChat(it.roomId, it.name)
            }
            else -> {
                if (it.role == "host") ChatEngine.startHost(it.roomId, it.name) { m -> toast(m) }
                showChat(it.roomId, it.name)
            }
        }
    }

    private fun askName() {
        val et = EditText(this).apply {
            setText(ChatEngine.userName); setSingleLine()
            filters = arrayOf(InputFilter.LengthFilter(24))
        }
        AlertDialog.Builder(this).setTitle("Nama pengguna").setView(et)
            .setPositiveButton("Simpan") { _, _ ->
                val n = et.text.toString().trim()
                if (n.isNotEmpty()) { ChatEngine.setUserName(n); showHome() }
            }.setNegativeButton("Batal", null).show()
    }

    private fun askCreateRoom() {
        val et = EditText(this).apply {
            setText("Ruang ${ChatEngine.userName}"); setSingleLine()
            filters = arrayOf(InputFilter.LengthFilter(30))
        }
        AlertDialog.Builder(this).setTitle("Buat ruang").setView(et)
            .setPositiveButton("Buat") { _, _ ->
                val n = et.text.toString().trim()
                if (n.isNotEmpty()) {
                    val rid = Protocol.newId()
                    ChatEngine.startHost(rid, n) { m -> toast(m) }
                    showChat(rid, n)
                }
            }.setNegativeButton("Batal", null).show()
    }

    // ---------- layar chat ----------
    private fun showChat(roomId: String, name: String) {
        screen = "chat"
        chatRoomId = roomId
        chatRoomName = name
        ChatEngine.viewingRoom = roomId
        ChatEngine.clearUnread(roomId)

        val root = column()
        val header = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
        header.addView(chip("\u2190") { showHome() })
        val titleBox = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        titleBox.setPadding(dp(12), 0, dp(8), 0)
        titleBox.addView(label(name, 17f, c.text, true))
        val st = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
        val dot = label("\u25cf", 12f, c.muted)
        val stt = label("", 12f, c.muted)
        stt.setPadding(dp(4), 0, 0, 0)
        st.addView(dot); st.addView(stt)
        titleBox.addView(st)
        stateDot = dot; stateText = stt
        header.addView(titleBox, lp(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        header.addView(chip("\u22ee") { chatMenu() })
        root.addView(header)

        val list = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        list.setPadding(0, dp(10), 0, dp(10))
        msgList = list
        val scroll = ScrollView(this).apply { addView(list) }
        msgScroll = scroll
        root.addView(scroll, lp(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f))

        val row = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
        val et = EditText(this).apply {
            hint = "Tulis pesan"
            setHintTextColor(c.muted)
            setTextColor(c.text)
            typeface = tf
            textSize = 15f
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_SENTENCES or InputType.TYPE_TEXT_FLAG_MULTI_LINE
            maxLines = 4
            background = rounded(c.surface, 12)
            setPadding(dp(14), dp(10), dp(14), dp(10))
        }
        input = et
        row.addView(et, lp(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        val sb = chip("Kirim", true) { doSend() }
        sendBtn = sb
        val sbp = lp(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT)
        sbp.leftMargin = dp(8)
        row.addView(sb, sbp)
        root.addView(row)

        setContentView(root)
        renderMessages()
        updateChatState(ChatEngine.state, ChatEngine.memberCount)
    }

    private fun renderMessages() {
        val list = msgList ?: return
        list.removeAllViews()
        val fmt = SimpleDateFormat("HH:mm", Locale.getDefault())
        val maxW = (resources.displayMetrics.widthPixels * 0.72f).toInt()
        for (row in ChatEngine.store.history(chatRoomId)) {
            val mine = row.outgoing
            val bubble = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                background = rounded(if (mine) c.accent else c.surface, 14)
                setPadding(dp(12), dp(8), dp(12), dp(6))
            }
            val fg = if (mine) c.onAccent else c.text
            if (!mine) bubble.addView(label(row.senderName, 11f, c.accent, true))
            val body = label(row.body, 15f, fg)
            body.maxWidth = maxW
            bubble.addView(body)
            val meta = label(fmt.format(Date(row.ts)) + if (row.status == "pending") "  \u23f3" else "", 10f,
                if (mine) c.onAccent else c.muted)
            meta.gravity = Gravity.END
            bubble.addView(meta)
            val p = lp(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT)
            p.gravity = if (mine) Gravity.END else Gravity.START
            p.bottomMargin = dp(6)
            list.addView(bubble, p)
        }
        msgScroll?.post { msgScroll?.fullScroll(View.FOCUS_DOWN) }
    }

    private fun updateChatState(state: String, members: Int) {
        val active = ChatEngine.sessionRoomId == chatRoomId
        val (color, text) = if (!active) Pair(c.muted, "Offline \u00b7 hanya riwayat") else when (state) {
            "connected" -> Pair(0xFF43A047.toInt(), "Tersambung \u00b7 $members anggota")
            "connecting" -> Pair(0xFFFB8C00.toInt(), "Menyambung...")
            "reconnecting" -> Pair(0xFFFB8C00.toInt(), "Menyambung ulang...")
            "disconnected" -> Pair(c.accent, "Terputus")
            else -> Pair(c.muted, "Tidak tersambung")
        }
        stateDot?.setTextColor(color)
        stateText?.text = text
        input?.isEnabled = active
        sendBtn?.alpha = if (active) 1f else 0.4f
    }

    private fun doSend() {
        val et = input ?: return
        val text = et.text.toString().trim()
        if (text.isEmpty()) return
        if (ChatEngine.sessionRoomId != chatRoomId) { toast("Ruang ini sedang offline"); return }
        et.setText("")
        ChatEngine.send(text) { m -> toast(m) }
    }

    private fun chatMenu() {
        AlertDialog.Builder(this)
            .setItems(arrayOf("Keluar dari ruang", "Hapus riwayat ruang ini")) { _, which ->
                if (which == 0) {
                    if (ChatEngine.sessionRoomId == chatRoomId) ChatEngine.leave()
                    updateChatState(ChatEngine.state, ChatEngine.memberCount)
                } else {
                    AlertDialog.Builder(this).setTitle("Hapus riwayat")
                        .setMessage("Hapus semua riwayat ruang ini di perangkat ini?")
                        .setPositiveButton("Hapus") { _, _ ->
                            ChatEngine.store.clearHistory(chatRoomId); renderMessages()
                        }.setNegativeButton("Batal", null).show()
                }
            }.show()
    }

    private fun refreshCurrent() {
        if (screen == "home") renderRooms() else { renderMessages(); updateChatState(ChatEngine.state, ChatEngine.memberCount) }
    }

    // ---------- ChatEngine.Ui ----------
    override fun onRoomsChanged() { if (screen == "home") renderRooms() }

    override fun onMessage(roomId: String) {
        if (screen == "chat" && roomId == chatRoomId) renderMessages()
    }

    override fun onState(state: String, members: Int) {
        if (screen == "chat") updateChatState(state, members) else renderRooms()
    }
}
