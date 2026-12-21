#!/usr/bin/env bash
# The setup code of the administrator account, from the server log read on stdin; the
# last one if the server started more than once. Fails when the log has none.
#   docker compose logs api | scripts/setup-code.sh
set -euo pipefail
code=$(grep -oE '[A-Z2-9]{4}(-[A-Z2-9]{4}){3}' | tail -1 || true)
test -n "$code" || { echo "no setup code in the log" >&2; exit 1; }
echo "$code"
