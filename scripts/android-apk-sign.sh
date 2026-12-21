#!/usr/bin/env bash
# Signs the APK built by scripts/android-apk-build.sh ($1) into $2 (#540, ADR 0041).
#
# Needs the Android SDK (ANDROID_HOME) and Java 17.
#
# With ANDROID_KEYSTORE (base64 of a .jks) and ANDROID_KEYSTORE_PASSWORD, the APK is signed
# with that key, alias "trameo", and signed=permanent is written to $GITHUB_OUTPUT. Only the
# signing step of a release gets them. Without them, a key made for this build signs it: the
# APK installs, but a later version signed with another key cannot replace it.
set -euo pipefail

in=$(realpath "$1")
out=$(realpath -m "$2")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

tools="$ANDROID_HOME/build-tools/$(find "$ANDROID_HOME/build-tools" -mindepth 1 -maxdepth 1 -printf '%f\n' | sort -V | tail -1)"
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
mkdir -p "$(dirname "$out")"
TRAMEO_KS_PASS="$password" "$tools/apksigner" sign --ks "$keystore" --ks-key-alias trameo \
  --ks-pass env:TRAMEO_KS_PASS --key-pass env:TRAMEO_KS_PASS --out "$out" "$in"
"$tools/apksigner" verify "$out"
echo "APK: $out ($signed key)"
if [ -n "${GITHUB_OUTPUT:-}" ]; then echo "signed=$signed" >> "$GITHUB_OUTPUT"; fi
