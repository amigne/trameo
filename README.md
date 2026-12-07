# Trameo

Application de notes et de connaissances **local-first** et auto-hébergée, sous [licence BSD 3-Clause](LICENSE). Elle s'inspire de Notion, AFFiNE, Obsidian et Confluence.

- Guide d'utilisation (anglais et français) : [docs/users/](docs/users/README.md)
- Architecture : [docs/architecture.md](docs/architecture.md)
- Décisions : [docs/adr/](docs/adr/)
- Importer des notes (Obsidian, Notion — par archive ou par connexion —, Joplin, AFFiNE, Markdown) : [docs/import.md](docs/import.md)
- Sauvegarder et restaurer l'instance (sauvegarde quotidienne prouvée par une restauration, alertes) : [docs/sauvegarde.md](docs/sauvegarde.md)

## Déployer

Il suffit de Docker. Le fichier `docker-compose.yml` contient toutes les dépendances (PostgreSQL 19, Caddy).

```bash
cp .env.example .env    # changer au moins POSTGRES_PASSWORD
docker compose up -d --build
```

Pour que la fenêtre « À propos » indique le commit déployé, le donner à la construction : `TRAMEO_BUILD_COMMIT=$(git rev-parse HEAD) docker compose up -d --build`. Une version publiée se construit avec `TRAMEO_BUILD_RELEASE=true` : la fenêtre montre alors sa date de compilation au lieu du commit.

L'application répond sur `http://<hôte>/`. Pour activer le TLS automatique, il suffit de mettre un nom de domaine dans `TRAMEO_SITE_ADDRESS`.

Derrière un autre reverse proxy (Traefik, nginx…) qui termine le TLS : laisser `TRAMEO_SITE_ADDRESS=:80`, faire pointer le proxy vers le service `caddy` (port 80), et donner l'adresse ou le réseau du proxy dans `TRAMEO_TRUSTED_PROXIES`. Pour vérifier : se connecter, contrôler que le cookie `trameo_session` porte `Secure` et que les journaux de `api` ne signalent pas de requête en HTTP simple (voir [architecture, section 7.1](docs/architecture.md#71-déploiement-en-conteneurs)).

Au premier démarrage, Trameo n'a aucun compte. Il écrit dans son journal un code de configuration ; l'écran d'accueil le demande pour créer le compte administrateur :

```bash
docker compose logs api | grep -i "code de configuration"
```

Les autres comptes se créent par lien d'invitation (menu du compte, « Administration »). Pour un mot de passe oublié : `docker compose exec api trameo reset-password <adresse>`.

## Développer

Prérequis : [uv](https://docs.astral.sh/uv/) (installe Python 3.15 et gère `.venv`), Node 22+, pnpm et Docker.

```bash
cp .env.example .env
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d postgres
(cd server && uv sync && uv run trameo serve --reload --migrate)   # API sur :8000, code de configuration dans le journal
pnpm install && pnpm dev                                         # interface sur :5173
```

| Partie              | Vérifications                                                                   |
| ------------------- | ------------------------------------------------------------------------------- |
| Serveur (`server/`) | `uv run ruff check .` · `uv run mypy` · `uv run lint-imports` · `uv run pytest` |
| Frontend            | `pnpm lint` · `pnpm typecheck` · `pnpm test` · `pnpm build`                     |
| Client d'API        | `pnpm api:generate` après toute modification de l'API                           |

## Structure

```
apps/web/             interface React (Vite, TypeScript 7)
packages/ui/          jetons de design et composants
packages/api-client/  client typé généré depuis l'OpenAPI du serveur
server/               paquet Python trameo (FastAPI, géré par uv)
deploy/               Caddyfile et image du frontend
docs/                 architecture et ADR
```
