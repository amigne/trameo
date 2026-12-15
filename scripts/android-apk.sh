#!/usr/bin/env bash
# Builds the signed Android APK of Trameo (#92, ADR 0041) into $1.
#
# Needs the Android SDK and NDK (ANDROID_HOME, ANDROID_NDK_LATEST_HOME or NDK_HOME), Java 17,
# the aarch64-linux-android Rust target and the web app built (apps/web/dist).
#
# Signing: with ANDROID_KEYSTORE (base64 of a .jks) and ANDROID_KEYSTORE_PASSWORD, the APK is
# signed with that key, alias "trameo", and SIGNED=permanent is written to $GITHUB_OUTPUT.
# Without them, a key made for this build signs it: the APK installs, but a later version
# signed with another key cannot replace it.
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
cp -r "$work/icons/android/." src-tauri/gen/android/app/src/main/res/
# Trameo's activity, which keeps the page out of the system bars (#393), replaces the
# generated one; it must still be in the package of the application.
activity=$(find src-tauri/gen/android/app/src/main -name MainActivity.kt)
test -n "$activity"
test "$(printf '%s\n' "$activity" | wc -l)" -eq 1
grep -qx 'package io.github.amigne.trameo' "$activity"
cp android/MainActivity.kt "$activity"

pnpm tauri android build --apk --target aarch64 --ci "${config[@]}"
unsigned=$(find src-tauri/gen/android/app/build/outputs/apk -name '*-unsigned.apk' | head -1)
test -n "$unsigned"

tools="$ANDROID_HOME/build-tools/$(ls "$ANDROID_HOME/build-tools" | sort -V | tail -1)"
keystore="$work/trameo.jks"
if [ -n "${ANDROID_KEYSTORE:-}" ] && [ -n "${ANDROID_KEYSTORE_PASSWORD:-}" ]; then
  printf '%s' "$ANDROID_KEYSTORE" | base64 -d > "$keystore"
  password="$ANDROID_KEYSTORE_PASSWORD"
  signed=permanent
else
  echo "No ANDROID_KEYSTORE: the APK is signed with a key made for this build only."
  password=$(head -c 24 /dev/urandom | base64)
  keytool -genkeypair -keystore "$keystore" -storepass "$password" -keypass "$password" \
    -alias trameo -keyalg RSA -keysize 4096 -validity 10000 -dname "CN=Trameo test build" \
    > /dev/null
  signed=temporary
fi
"$tools/zipalign" -p -f 4 "$unsigned" "$work/aligned.apk"
TRAMEO_KS_PASS="$password" "$tools/apksigner" sign --ks "$keystore" --ks-key-alias trameo \
  --ks-pass env:TRAMEO_KS_PASS --key-pass env:TRAMEO_KS_PASS --out "$out" "$work/aligned.apk"
"$tools/apksigner" verify "$out"
echo "APK: $out ($signed key)"
if [ -n "${GITHUB_OUTPUT:-}" ]; then echo "signed=$signed" >> "$GITHUB_OUTPUT"; fi
