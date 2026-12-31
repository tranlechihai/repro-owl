#!/bin/sh
# Makes ReproOwl.app in the root of this repo. Needs only Xcode's own tools. The app belongs to this folder: run this again after moving it.
set -e
cd "$(dirname "$0")"
root="$(cd ../.. && pwd)"
app="$root/ReproOwl.app"
new="$(mktemp -d)/ReproOwl.app"
mkdir -p "$new/Contents/MacOS" "$new/Contents/Resources"
swiftc -O -swift-version 5 -target "$(uname -m)-apple-macos13" main.swift -o "$new/Contents/MacOS/ReproOwl"
cp icon.icns "$new/Contents/Resources/icon.icns"
cat > "$new/Contents/Info.plist" <<P
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleName</key><string>ReproOwl</string>
<key>CFBundleIdentifier</key><string>com.reproowl.desktop</string>
<key>CFBundleExecutable</key><string>ReproOwl</string>
<key>CFBundleIconFile</key><string>icon</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>0.7.0</string>
<key>CFBundleVersion</key><string>5</string>
<key>LSMinimumSystemVersion</key><string>13.0</string>
<key>NSHighResolutionCapable</key><true/>
<key>NSRemovableVolumesUsageDescription</key><string>ReproOwl và game nằm trên ổ này.</string>
<key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
<key>ReproOwlFolder</key><string>$root</string>
</dict></plist>
P
codesign --force --sign - "$new"
rm -rf "$app"
ditto "$new" "$app"
rm -rf "$(dirname "$new")"
echo "$app"
