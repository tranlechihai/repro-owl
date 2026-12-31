#!/bin/bash
# Builds two iOS apps next to this file: Mango.app with the six planted faults, MangoClean.app without them.
set -euo pipefail
cd "$(dirname "$0")"

build() {
    local name=$1 faults=$2
    rm -rf "$name.app"
    mkdir "$name.app"
    xcrun --sdk iphoneos clang -fobjc-arc -fmodules -O1 -arch arm64 -mios-version-min=16.0 -DFAULTS="$faults" \
        -framework UIKit -framework Foundation -framework QuartzCore -o "$name.app/$name" MangoFarm.m
    cat > "$name.app/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleExecutable</key><string>$name</string>
    <key>CFBundleIdentifier</key><string>dev.reproowl.$name</string>
    <key>CFBundleName</key><string>$name</string>
    <key>CFBundleDisplayName</key><string>$name</string>
    <key>CFBundlePackageType</key><string>APPL</string>
    <key>CFBundleShortVersionString</key><string>1.0</string>
    <key>CFBundleVersion</key><string>1</string>
    <key>MinimumOSVersion</key><string>16.0</string>
    <key>CFBundleSupportedPlatforms</key><array><string>iPhoneOS</string></array>
    <key>UIDeviceFamily</key><array><integer>1</integer><integer>2</integer></array>
    <key>UILaunchScreen</key><dict/>
    <key>UISupportedInterfaceOrientations</key><array><string>UIInterfaceOrientationPortrait</string></array>
    <key>UIRequiresFullScreen</key><true/>
</dict>
</plist>
PLIST
    echo "$PWD/$name.app"
}

build Mango 1
build MangoClean 0
