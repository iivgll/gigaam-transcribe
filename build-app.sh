#!/usr/bin/env bash
# Собирает /Applications/GigaAM.app — shell-launcher + Info.plist + иконка.
set -euo pipefail
cd "$(dirname "$0")"

HERE="$(pwd)"
APP_NAME="GigaAM"
APP_DST="/Applications/${APP_NAME}.app"

# 1) генерим иконку (PIL должен быть в venv)
echo "→ генерю иконку…"
source .venv/bin/activate
python icon.py

# 2) собираем bundle
rm -rf "$APP_DST"
mkdir -p "$APP_DST/Contents/MacOS" "$APP_DST/Contents/Resources"

cat > "$APP_DST/Contents/MacOS/$APP_NAME" <<EOF
#!/bin/bash
[ -f "\$HOME/.zshrc" ] && source "\$HOME/.zshrc" 2>/dev/null
source "$HERE/.venv/bin/activate"
exec python "$HERE/app.py" "\$@"
EOF
chmod +x "$APP_DST/Contents/MacOS/$APP_NAME"

cp "$HERE/GigaAM.icns" "$APP_DST/Contents/Resources/"

cat > "$APP_DST/Contents/Info.plist" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleExecutable</key><string>GigaAM</string>
    <key>CFBundleIconFile</key><string>GigaAM.icns</string>
    <key>CFBundleIdentifier</key><string>local.gigaam.transcribe</string>
    <key>CFBundleName</key><string>GigaAM</string>
    <key>CFBundleDisplayName</key><string>GigaAM Transcribe</string>
    <key>CFBundlePackageType</key><string>APPL</string>
    <key>CFBundleShortVersionString</key><string>1.0</string>
    <key>CFBundleVersion</key><string>1</string>
    <key>LSMinimumSystemVersion</key><string>11.0</string>
    <key>NSHighResolutionCapable</key><true/>
    <key>CFBundleDocumentTypes</key>
    <array>
      <dict>
        <key>CFBundleTypeName</key><string>Видео и аудио</string>
        <key>CFBundleTypeRole</key><string>Viewer</string>
        <key>LSItemContentTypes</key>
        <array>
          <string>public.movie</string>
          <string>public.audiovisual-content</string>
          <string>public.audio</string>
        </array>
      </dict>
    </array>
</dict>
</plist>
EOF

xattr -dr com.apple.quarantine "$APP_DST" 2>/dev/null || true
# обновляем кэш Launch Services чтобы иконка подхватилась
/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -f "$APP_DST" 2>/dev/null || true

echo "✓ собрано: $APP_DST"
echo "→ перетащи в Dock или открывай двойным кликом"
