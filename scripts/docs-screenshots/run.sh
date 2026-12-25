#!/usr/bin/env bash
# Screenshots of the user guide (#46): starts a disposable Trameo (its own compose
# project, images and volumes), fills it with demo content and takes the screenshots
# with Playwright, then removes everything. Never points at a real instance.
#   pnpm docs:screenshots            # every language
#   DOCS_LANGUAGES=fr pnpm docs:screenshots
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
# The browsers of the image match the playwright-core of the repository.
PLAYWRIGHT_VERSION=$(node -p "require('$ROOT/package.json').devDependencies['playwright-core']")
PLAYWRIGHT_IMAGE=mcr.microsoft.com/playwright:v$PLAYWRIGHT_VERSION-noble
# Another name and port let two checkouts take screenshots at the same time.
PROJECT=${DOCS_SCREENSHOTS_PROJECT:-trameo-docs-screenshots}
PORT=${DOCS_SCREENSHOTS_PORT:-18090}

ENV_DIR=$(mktemp -d)
cat >"$ENV_DIR/.env" <<EOF
POSTGRES_PASSWORD=$(head -c 18 /dev/urandom | base64 | tr -dc 'A-Za-z0-9')
TRAMEO_HTTP_PORT=$PORT
TRAMEO_HTTPS_PORT=$((PORT + 1))
TRAMEO_SITE_ADDRESS=:80
TRAMEO_VERSION=docs-screenshots
# OAuth, whose consent page is shown, needs it (#815).
TRAMEO_PUBLIC_URL=http://localhost:$PORT
TRAMEO_SECRETS_KEY=$(head -c 32 /dev/urandom | base64)
# A mail server, so that the e-mail channel shows as available (nothing is sent to it).
TRAMEO_SMTP_HOST=localhost
EOF
compose() {
  docker compose -p "$PROJECT" --env-file "$ENV_DIR/.env" -f "$ROOT/docker-compose.yml" "$@"
}
cleanup() {
  status=$?
  if [ "$status" -ne 0 ]; then
    echo "Failed: the end of the server log follows." >&2
    compose logs --tail 60 api worker >&2 || true
  fi
  docker rm -f "$PROJECT-llm" >/dev/null 2>&1 || true
  compose --profile pdf down -v --remove-orphans >/dev/null 2>&1 || true
  # The images built for this run (TRAMEO_VERSION above).
  docker image rm "${TRAMEO_IMAGES:-ghcr.io/amigne}/trameo-server:docs-screenshots" \
    "${TRAMEO_IMAGES:-ghcr.io/amigne}/trameo-web:docs-screenshots" >/dev/null 2>&1 || true
  rm -rf "$ENV_DIR"
}
trap cleanup EXIT

# The reference module's package, shown in the administration (#108): built here, where
# pnpm and uv are, and read by the screenshots from the repository.
pnpm --dir "$ROOT" --filter trameo-block-progress package >/dev/null
(cd "$ROOT/server" && uv run trameo module pack ../extensions/progress >/dev/null)

echo "Starting a disposable Trameo on port $PORT…"
compose --profile pdf up -d --build --wait
code=$(compose logs api | "$ROOT/scripts/setup-code.sh")

# A stand-in model for the assistant screenshots, on the network of the disposable Trameo.
docker run -d --rm --name "$PROJECT-llm" --network "${PROJECT}_default" --network-alias fake-llm \
  -v "$ROOT/scripts/docs-screenshots:/app:ro" -w /app \
  "$PLAYWRIGHT_IMAGE" node fake-llm.mjs >/dev/null

docker run --rm --network host --ipc host \
  --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -e TRAMEO_URL="http://127.0.0.1:$PORT" \
  -e TRAMEO_SETUP_CODE="$code" \
  -e FAKE_LLM_URL="http://fake-llm:8080/v1" \
  -e DOCS_LANGUAGES="${DOCS_LANGUAGES:-en,fr}" \
  -v "$ROOT:/work" -w /work \
  "$PLAYWRIGHT_IMAGE" node scripts/docs-screenshots/shoot.mjs
