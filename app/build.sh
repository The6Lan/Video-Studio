#!/bin/bash
# 构建 macOS .app
# 用法：cd app && ./build.sh [输出目录，默认 ../dist]
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
OUT="${1:-$ROOT/dist}"
APP="$OUT/懒大王视频工作台.app"

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources/studio/assets" "$APP/Contents/Resources/studio/scripts"

echo "1/4 编译 Swift 外壳…"
swiftc -O "$HERE/StudioApp.swift" -o "$APP/Contents/MacOS/VideoStudio" \
  -framework Cocoa -framework WebKit

echo "2/4 复制前端与引擎…"
cp "$ROOT/studio/server.py" "$ROOT/studio/index.html" "$APP/Contents/Resources/studio/"
cp "$ROOT/studio/assets/"* "$APP/Contents/Resources/studio/assets/"
cp "$ROOT/studio/scripts/"* "$APP/Contents/Resources/studio/scripts/"
cp "$HERE/icon.icns" "$APP/Contents/Resources/icon.icns"

echo "3/4 写 Info.plist…"
cat > "$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>懒大王视频工作台</string>
  <key>CFBundleDisplayName</key><string>懒大王视频工作台</string>
  <key>CFBundleExecutable</key><string>VideoStudio</string>
  <key>CFBundleIdentifier</key><string>local.lazysheep.videostudio</string>
  <key>CFBundleVersion</key><string>1.0</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleIconFile</key><string>icon.icns</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSAppTransportSecurity</key>
  <dict><key>NSAllowsLocalNetworking</key><true/></dict>
  <key>LSApplicationCategoryType</key><string>public.app-category.productivity</string>
</dict>
</plist>
PLIST

echo "4/4 完成 → $APP"
echo "可以直接 open \"$APP\" 或把它拖进 /Applications"
