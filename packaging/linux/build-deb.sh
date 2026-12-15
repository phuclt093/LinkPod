#!/usr/bin/env bash
# Đóng gói file .deb nhấp đúp cài đặt LinkPod cho Ubuntu / Linux Mint / Debian
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DEFAULT_VER="$(tr -d '[:space:]' < "$ROOT_DIR/VERSION" 2>/dev/null || echo 1.0.0)"
VERSION="${LINKPOD_VERSION:-$DEFAULT_VER}"
ARCH="$(dpkg --print-architecture 2>/dev/null || echo amd64)"
PKG_NAME="linkpod_${VERSION}_${ARCH}"
STAGE="$ROOT_DIR/build/deb-stage/$PKG_NAME"
OUT_DIR="$ROOT_DIR/dist"
OUT_DEB="$OUT_DIR/${PKG_NAME}.deb"

echo "==> 1. Chuẩn bị cây thư mục gói Debian ($PKG_NAME)..."
rm -rf "$STAGE"
mkdir -p \
  "$STAGE/DEBIAN" \
  "$STAGE/usr/share/linkpod/linkpod" \
  "$STAGE/usr/share/linkpod/assets" \
  "$STAGE/usr/bin" \
  "$STAGE/usr/share/applications" \
  "$STAGE/usr/share/icons/hicolor/scalable/apps" \
  "$STAGE/usr/share/doc/linkpod" \
  "$OUT_DIR"

cp "$ROOT_DIR/linkpod-app" "$STAGE/usr/share/linkpod/linkpod-app"
chmod 755 "$STAGE/usr/share/linkpod/linkpod-app"
printf '%s\n' "${VERSION}" > "$STAGE/usr/share/linkpod/VERSION"
cp "$ROOT_DIR/linkpod/"*.py "$STAGE/usr/share/linkpod/linkpod/"
cp "$ROOT_DIR/linkpod/styles.css" "$STAGE/usr/share/linkpod/linkpod/"
cp "$ROOT_DIR/assets/linkpod-icon.svg" "$STAGE/usr/share/linkpod/assets/linkpod-icon.svg"
cp "$ROOT_DIR/assets/linkpod-icon.svg" "$STAGE/usr/share/icons/hicolor/scalable/apps/linkpod.svg"
[ -f "$ROOT_DIR/LICENSE" ] && cp "$ROOT_DIR/LICENSE" "$STAGE/usr/share/doc/linkpod/copyright"
[ -f "$ROOT_DIR/README.md" ] && cp "$ROOT_DIR/README.md" "$STAGE/usr/share/doc/linkpod/README.md"

cat > "$STAGE/usr/bin/linkpod" <<'EOF'
#!/usr/bin/env bash
exec /usr/bin/env python3 /usr/share/linkpod/linkpod-app "$@"
EOF
chmod 755 "$STAGE/usr/bin/linkpod"

cat > "$STAGE/usr/share/applications/linkpod.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Version=1.0
Name=LinkPod
GenericName=Video Downloader
Comment=Tải video & âm thanh siêu tốc từ mọi trang web (YouTube, Facebook, TikTok, HLS...)
Keywords=linkpod;video;download;youtube;tiktok;facebook;
Exec=/usr/bin/linkpod %U
Icon=linkpod
Terminal=false
Categories=Network;AudioVideo;
StartupNotify=true
EOF

if command -v desktop-file-validate >/dev/null 2>&1; then
  desktop-file-validate "$STAGE/usr/share/applications/linkpod.desktop"
fi

INSTALLED_KB="$(du -sk "$STAGE/usr" | awk '{print $1}')"

cat > "$STAGE/DEBIAN/control" <<EOF
Package: linkpod
Version: ${VERSION}
Section: video
Priority: optional
Architecture: ${ARCH}
Installed-Size: ${INSTALLED_KB}
Maintainer: LinkPod Contributors <linkpod@localhost>
Depends: python3, python3-gi, gir1.2-gtk-3.0, ffmpeg
Recommends: yt-dlp
Description: LinkPod — Công cụ tải video & âm thanh siêu tốc từ mọi trang web
 LinkPod là ứng dụng tải video gọn nhẹ thuộc hệ sinh thái Pod, hỗ trợ hơn 1,000
 trang web (YouTube 4K/MP3, Facebook, TikTok, Instagram, X, Bilibili, HLS .m3u8).
 Tự động tải/cập nhật lõi yt-dlp, hỗ trợ tải song song, phụ đề và quản lý thư mục.
EOF

cat > "$STAGE/DEBIAN/postinst" <<'EOF'
#!/usr/bin/env bash
set -e
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -f -t /usr/share/icons/hicolor >/dev/null 2>&1 || true
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database /usr/share/applications >/dev/null 2>&1 || true
exit 0
EOF
chmod 755 "$STAGE/DEBIAN/postinst"

echo "==> 2. Đóng gói $OUT_DEB..."
dpkg-deb --root-owner-group --build "$STAGE" "$OUT_DEB"
ls -lh "$OUT_DEB"
