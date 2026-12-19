#!/bin/sh
# Membangun dist/domchat-lite_<versi>_all.deb  (butuh: dpkg-deb)
set -e
VERSION="${1:-0.1.0}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PKG="$ROOT/dist/domchat-lite_${VERSION}_all"
rm -rf "$PKG"
mkdir -p "$PKG/DEBIAN" "$PKG/usr/lib/domchat-lite" "$PKG/usr/bin" \
         "$PKG/usr/share/applications" "$PKG/usr/share/icons/hicolor/256x256/apps" \
         "$PKG/usr/share/doc/domchat-lite"

cp -r "$ROOT/desktop/domchat" "$PKG/usr/lib/domchat-lite/domchat"
cp "$ROOT/desktop/run.py" "$PKG/usr/lib/domchat-lite/run.py"
find "$PKG/usr/lib/domchat-lite" -name '__pycache__' -type d -prune -exec rm -rf {} +
cp "$ROOT/desktop/assets/domchat-lite.png" "$PKG/usr/share/icons/hicolor/256x256/apps/domchat-lite.png"
cp "$ROOT/LICENSE" "$PKG/usr/share/doc/domchat-lite/copyright"

cat > "$PKG/usr/bin/domchat-lite" <<'WRAP'
#!/bin/sh
exec python3 /usr/lib/domchat-lite/run.py "$@"
WRAP

cat > "$PKG/usr/share/applications/domchat-lite.desktop" <<'DESK'
[Desktop Entry]
Type=Application
Name=DomChat Lite
Comment=Chat lokal offline lewat Wi-Fi/LAN
Exec=domchat-lite
Icon=domchat-lite
Terminal=false
Categories=Network;Chat;InstantMessaging;
DESK

find "$PKG" -type d -exec chmod 755 {} +
find "$PKG" -type f -exec chmod 644 {} +
chmod 755 "$PKG/usr/bin/domchat-lite" "$PKG/usr/lib/domchat-lite/run.py"

SIZE=$(du -sk "$PKG/usr" | cut -f1)
cat > "$PKG/DEBIAN/control" <<CTRL
Package: domchat-lite
Version: ${VERSION}
Section: net
Priority: optional
Architecture: all
Depends: python3 (>= 3.8), python3-tk
Recommends: fonts-montserrat
Installed-Size: ${SIZE}
Maintainer: DomChat Lite <noreply@example.com>
Description: Chat lokal offline lewat Wi-Fi/LAN
 DomChat Lite adalah aplikasi chat peer-to-peer di jaringan lokal tanpa
 internet dan tanpa server. Satu perangkat membuat ruang (host), perangkat
 lain di jaringan yang sama bergabung. Riwayat chat disimpan lokal (SQLite).
 Dapat berkomunikasi dengan aplikasi DomChat Lite untuk Android.
CTRL

dpkg-deb --root-owner-group --build "$PKG" "$ROOT/dist/domchat-lite_${VERSION}_all.deb"
echo "Selesai: dist/domchat-lite_${VERSION}_all.deb"
