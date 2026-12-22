#!/usr/bin/env bash
# Builds the Android APK of Trameo (#92, ADR 0041), aligned but not signed, into $1;
# scripts/android-apk-sign.sh signs it. The build runs the code of many dependencies:
# it never sees the signing key (#540).
#
# Needs the Android SDK and NDK (ANDROID_HOME, ANDROID_NDK_LATEST_HOME or NDK_HOME), Java 17,
# the aarch64-linux-android Rust target and the web app built (apps/web/dist).
#
# VERSION (optional): version of the APK; a pre-release keeps its numbers only.
set -euo pipefail

out=$(realpath -m "$1")
root=$(cd "$(dirname "$0")/.." && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
export NDK_HOME="${NDK_HOME:-${ANDROID_NDK_LATEST_HOME:-}}"

cd "$root/apps/desktop"
config=()
if [ -n "${VERSION:-}" ]; then config=(--config "{\"version\":\"${VERSION%%-*}\"}"); fi

# The Android project is generated from tauri.conf.json, then gets the icons of the application.
rm -rf src-tauri/gen/android
pnpm tauri android init --ci "${config[@]}"
pnpm tauri icon ../web/public/favicon.svg -o "$work/icons" > /dev/null
cp -R "$work/icons/android/." src-tauri/gen/android/app/src/main/res/
# Trameo's activity, which keeps the page out of the system bars (#393), replaces the
# generated one; it must still be in the package of the application.
activity=$(find src-tauri/gen/android/app/src/main -name MainActivity.kt)
test -n "$activity"
test "$(printf '%s\n' "$activity" | wc -l)" -eq 1
grep -qx 'package io.github.amigne.trameo' "$activity"
cp android/MainActivity.kt "$activity"
# The Keystore vault of the device token (#634), called by the Rust code through JNI.
cp android/TokenVault.kt "$(dirname "$activity")/TokenVault.kt"
# No backup nor device transfer of the app's data (#472): the device token and the WebView's
# copies of documents stay on the device. allowBackup for Android 11 and older, the
# extraction rules for Android 12 and later (where allowBackup leaves transfers on).
manifest=src-tauri/gen/android/app/src/main/AndroidManifest.xml
if grep -q 'android:allowBackup\|android:dataExtractionRules' "$manifest"; then
  echo "The generated manifest already sets its backup rules: check them." >&2
  exit 1
fi
sed -i 's|<application|<application android:allowBackup="false" android:fullBackupContent="false" android:dataExtractionRules="@xml/data_extraction_rules"|' "$manifest"
test "$(grep -c 'android:allowBackup="false"' "$manifest")" -eq 1
mkdir -p src-tauri/gen/android/app/src/main/res/xml
cp android/data_extraction_rules.xml src-tauri/gen/android/app/src/main/res/xml/

pnpm tauri android build --apk --target aarch64 --ci "${config[@]}"
unsigned=$(find src-tauri/gen/android/app/build/outputs/apk -name '*-unsigned.apk' | head -1)
test -n "$unsigned"

tools="$ANDROID_HOME/build-tools/$(find "$ANDROID_HOME/build-tools" -mindepth 1 -maxdepth 1 -printf '%f\n' | sort -V | tail -1)"
mkdir -p "$(dirname "$out")"
"$tools/zipalign" -p -f 4 "$unsigned" "$out"
# The rules reached the built APK.
"$tools/aapt2" dump xmltree --file AndroidManifest.xml "$out" > "$work/manifest.txt"
grep -q 'allowBackup.*=false' "$work/manifest.txt"
grep -q 'dataExtractionRules' "$work/manifest.txt"
echo "Unsigned APK: $out"
