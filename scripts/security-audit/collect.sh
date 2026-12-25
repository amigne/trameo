#!/usr/bin/env bash
# The reports of the dependency audit (#512, #817) of one checkout, for report.mjs (every
# night) and check.mjs (in the CI):
#
#   scripts/security-audit/collect.sh <checkout> <reports-dir>
#
# Writes pip.json (server/uv.lock), pnpm.json (pnpm-lock.yaml, development dependencies
# included) and cargo.json (the native clients' Cargo.lock). Each tool exits non-zero when
# it finds something: the report written is what counts, and a missing or invalid report
# stops the script. Needs uv, pnpm, curl and Linux on x86-64.
set -euo pipefail

checkout=$(realpath "$1")
mkdir -p "$2"
reports=$(realpath "$2")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

# valid <report> <key that every report has>
valid() {
  python3 -I -c 'import json, sys
report = json.load(open(sys.argv[1]))
assert sys.argv[2] in report, report' "$1" "$2"
}

cd "$checkout/server"
uv export --frozen --all-groups --all-extras --no-emit-project -q \
  | grep -v '^-e ' > "$work/requirements.txt"
uvx --from pip-audit==2.10.1 pip-audit -r "$work/requirements.txt" \
  --require-hashes --disable-pip --progress-spinner off \
  --format json -o "$reports/pip.json" || true
valid "$reports/pip.json" dependencies

cd "$checkout"
pnpm audit --json > "$reports/pnpm.json" || true
valid "$reports/pnpm.json" advisories

# The published binary, pinned by its digest: compiling it takes minutes.
version=0.23.0
name="cargo-audit-x86_64-unknown-linux-musl-v$version"
curl -fsSL -o "$work/cargo-audit.tgz" \
  "https://github.com/rustsec/rustsec/releases/download/cargo-audit%2Fv$version/$name.tgz"
echo "4f01c74ed84b2dffd0b1d37012a62cdf2a92c96e25bdf8eec7fcc0d4d3eb7811  $work/cargo-audit.tgz" \
  | sha256sum -c - > /dev/null
tar -xzf "$work/cargo-audit.tgz" -C "$work"
"$work/$name/cargo-audit" audit --json --file apps/desktop/src-tauri/Cargo.lock \
  > "$reports/cargo.json" || true
valid "$reports/cargo.json" vulnerabilities
