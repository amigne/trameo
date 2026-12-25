# Trameo

Trameo is a **local-first**, self-hosted application for notes and knowledge, under the [BSD 3-Clause license](LICENSE). It takes inspiration from Notion, AFFiNE, Obsidian and Confluence. Your pages stay on your device and synchronize with your own server; it runs in the browser, on Windows and on Android, in English and in French.

- [User guide](docs/users/README.md) (English and French): using Trameo, [installing and updating a server](docs/users/en/installation.md), [backing up and restoring](docs/users/en/backup.md)
- [Importing notes](docs/import.md) from Obsidian, Notion, Joplin, AFFiNE or Markdown
- [Architecture](docs/architecture.md) and [decisions](docs/adr/)
- [Contributing](AGENTS.md): development, tests, branches, releases and hotfixes
- [Security policy](SECURITY.md): report a vulnerability in private

## Quick start

You only need Docker. In an empty folder:

```bash
curl -fsSLO https://raw.githubusercontent.com/amigne/trameo/master/docker-compose.yml
curl -fsSL -o .env https://raw.githubusercontent.com/amigne/trameo/master/.env.example
# In .env, choose POSTGRES_PASSWORD (required), for example with: openssl rand -base64 24
docker compose pull
docker compose up -d
docker compose logs api | grep -i "setup code"
```

Open `http://localhost/` and enter the setup code to create the administrator account. [Installing and updating a server](docs/users/en/installation.md) explains the rest: HTTPS, use behind another reverse proxy, PDF export, updates, forgotten passwords.

## Development

You need [uv](https://docs.astral.sh/uv/) (it installs Python 3.15 and manages `.venv`), Node 26 or later, pnpm and Docker.

```bash
cp .env.example .env    # choose POSTGRES_PASSWORD, also in TRAMEO_DATABASE_URL
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d postgres
(cd server && uv sync && uv run trameo serve --reload --migrate)   # API on :8000, setup code in the log
pnpm install && pnpm dev                                         # interface on :5173
```

The rules and the checks to run are in [AGENTS.md](AGENTS.md).

## Structure

```
apps/web/             interface (React, Vite, TypeScript 7)
apps/                 native clients (Tauri)
packages/ui/          design tokens and components
packages/editor/      page editor
packages/api-client/  typed client generated from the OpenAPI schema of the server
server/               Python package trameo (FastAPI, managed with uv)
extensions/           extension modules
deploy/               Caddyfile and image of the frontend
docs/                 user guide, architecture and ADRs
```
