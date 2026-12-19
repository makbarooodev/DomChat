# DomChat Lite

Chat lokal offline lewat Wi-Fi/LAN antara Debian (Python/Tkinter) dan Android (Kotlin). Tanpa internet, tanpa server.

## Instal
**Debian (.deb)** — `sudo apt install ./domchat-lite_0.2.0_all.deb` lalu jalankan `domchat-lite` atau cari "DomChat Lite" di menu aplikasi. Dependensi (python3-tk) ikut terpasang otomatis; font Montserrat direkomendasikan (`fonts-montserrat`).

**Android (.apk)** — salin `DomChatLite.apk` ke HP, izinkan "install dari sumber tidak dikenal", lalu instal.

## Cara pakai
1. Pastikan kedua perangkat di Wi-Fi/jaringan yang sama (atau hotspot salah satu perangkat).
2. Perangkat A: **Buat ruang**. Perangkat B: ruang muncul di daftar (●), ketuk/klik dua kali untuk bergabung.
3. Kirim pesan. Riwayat tersimpan lokal; ruang buatan sendiri bisa dibuka lagi (○) dengan riwayatnya.
Debian: menu Aplikasi → Nama pengguna / Ganti tema / Layar penuh (F11). Android: tombol Tema dan Ubah nama di beranda, menu ⋮ di dalam ruang.

## Build
GitHub Actions (`.github/workflows/build.yml`) membangun tes Python, `.deb`, dan `.apk` (artifact). Push tag `v*` untuk membuat Release otomatis.
Lokal: `sh debian/build-deb.sh 0.2.0` (butuh dpkg-deb); tes: `cd desktop && python3 -m unittest discover -s tests -v`.

## Arsitektur & protokol
UDP broadcast port 45454 untuk discovery, TCP (JSON per baris, UTF-8) untuk pesan, topologi bintang (host me-relay), anti-duplikat via `message_id`, auto-reconnect dengan backoff, outbox untuk pesan saat offline. Spesifikasi dan test vector: `protocol/specification.json`. Belum ada enkripsi: jangan kirim data sensitif.

## Struktur
```
desktop/domchat/{protocol,discovery,network,storage}.py, ui/app.py   # Debian
desktop/tests/                                                         # tes otomatis
debian/build-deb.sh                                                    # pembuat .deb
android/app/src/main/java/id/domchat/lite/                             # Android (core/ = protokol)
protocol/specification.json
```
