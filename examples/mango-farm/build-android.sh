#!/bin/bash
# Builds two Android apps next to this file: Mango.apk with the six planted faults, MangoClean.apk without them.
# Uses the Android tools that come with Unity, or ANDROID_HOME and JAVA_HOME if they are set.
set -euo pipefail
cd "$(dirname "$0")"

unity=$(ls -d /Applications/Unity/Hub/Editor/*/PlaybackEngines/AndroidPlayer 2>/dev/null | tail -1 || true)
sdk=${ANDROID_HOME:-$unity/SDK}
export JAVA_HOME=${JAVA_HOME:-$unity/OpenJDK}
tools=$(ls -d "$sdk"/build-tools/* | tail -1)
platform=$(ls -d "$sdk"/platforms/android-3* | tail -1)/android.jar
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

"$JAVA_HOME/bin/keytool" -genkeypair -keystore "$work/key" -storepass android -alias key -dname CN=Sample \
    -keyalg RSA -validity 10000 2>/dev/null

build() {
    local name=$1 id=$2 faults=$3 dir="$work/$1"
    mkdir -p "$dir/classes"
    sed "s/dev\.reproowl\.mango\"/$id\"/; s/\"\.MangoFarm\"/\"dev.reproowl.mango.MangoFarm\"/; s/label=\"Mango\"/label=\"$name\"/" \
        android/AndroidManifest.xml > "$dir/AndroidManifest.xml"
    echo "package dev.reproowl.mango; class Faults { static final boolean ON = $faults; }" > "$dir/Faults.java"
    "$JAVA_HOME/bin/javac" -nowarn --release 11 -classpath "$platform" -d "$dir/classes" android/MangoFarm.java "$dir/Faults.java"
    "$tools/d8" --min-api 26 --lib "$platform" --output "$dir" "$dir"/classes/dev/reproowl/mango/*.class
    "$tools/aapt2" link -o "$dir/app.apk" -I "$platform" --manifest "$dir/AndroidManifest.xml"
    (cd "$dir" && zip -q app.apk classes.dex)
    "$tools/zipalign" -f 4 "$dir/app.apk" "$name.apk"
    "$tools/apksigner" sign --ks "$work/key" --ks-pass pass:android --v4-signing-enabled false "$name.apk"
    echo "$PWD/$name.apk"
}

build Mango dev.reproowl.mango true
build MangoClean dev.reproowl.mangoclean false
