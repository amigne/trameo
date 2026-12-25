# Trameo

Application de notes et de connaissances **local-first** et auto-hébergée, sous [licence BSD 3-Clause](LICENSE). Elle s'inspire de Notion, AFFiNE, Obsidian et Confluence.

- Guide d'utilisation (anglais et français) : [docs/users/](docs/users/README.md)
- Architecture : [docs/architecture.md](docs/architecture.md)
- Décisions : [docs/adr/](docs/adr/)
- Importer des notes (Obsidian, Notion — par archive ou par connexion —, Joplin, AFFiNE, Markdown) : [docs/import.md](docs/import.md)
- Sauvegarder et restaurer l'instance (sauvegarde quotidienne prouvée par une restauration, alertes, chiffrement) : [docs/sauvegarde.md](docs/sauvegarde.md) ([English](docs/backup.md))

## Déployer

Il suffit de Docker, et des fichiers `docker-compose.yml` et `.env.example` du dépôt. `docker-compose.yml` contient toutes les dépendances (PostgreSQL 19 avec pgvector, Caddy). Chaque version publiée fournit ses images sur GHCR (`ghcr.io/amigne/trameo-server` et `ghcr.io/amigne/trameo-web`) : rien n'est compilé sur le serveur.

```bash
cp .env.example .env    # choisir POSTGRES_PASSWORD (obligatoire) ; TRAMEO_VERSION choisit la version
docker compose pull
docker compose up -d
```

`POSTGRES_PASSWORD` n'a pas de valeur par défaut : tant qu'il est vide, `docker compose` s'arrête avec un message. Choisir un mot de passe long et aléatoire, par exemple avec `openssl rand -base64 24`.

Pour mettre à jour : lire les notes de la version (les [releases](https://github.com/amigne/trameo/releases)), changer `TRAMEO_VERSION` dans `.env`, puis relancer les deux commandes. L'API applique les migrations à son démarrage. Toujours lancer `pull` avant `up` : quand l'image demandée manque, `up` la construit depuis les sources au lieu de la télécharger.

Export PDF produit par le serveur (facultatif, environ 1 Go de mémoire pendant un rendu) : `docker compose --profile pdf up -d` démarre aussi le service de rendu (Gotenberg), puis choisir « Produit par le serveur » dans Administration → Export PDF. Sans lui, les pages s'impriment par le navigateur.

Pour construire les images depuis les sources (une branche, un commit qui n'est pas publié) : `docker compose up -d --build`. Pour que la fenêtre « À propos » indique alors le commit déployé, le donner à la construction : `TRAMEO_BUILD_COMMIT=$(git rev-parse HEAD) docker compose up -d --build`.

### Publier une version

1. Le fichier `VERSION` fait foi. Une branche de version `dev-X.Y.Z` porte `X.Y.Z-dev`, écrit à sa création avec `node scripts/bump-version.mjs 0.2.0-dev`. Pour publier, retirer le suffixe avec `node scripts/bump-version.mjs 0.2.0` (pour une préversion, `0.2.0-rc.1`, comme son étiquette `v0.2.0-rc.1`), et le fusionner dans `dev`, puis `dev` dans `master`. Le script écrit `VERSION` et tous les fichiers qui portent la version (serveur, applications, client Windows, documents de l'API) et ajoute une version finale à la liste des versions du serveur, datée du jour ou de la date passée après le numéro, et à `.env.example`. `node scripts/bump-version.mjs --check`, lancé par la CI, vérifie qu'ils concordent.
2. Une fois la CI du commit de fusion de `master` réussie, poser l'étiquette sur ce commit : `git tag v0.2.0 <commit> && git push origin v0.2.0`.
3. Le workflow `release.yml` vérifie que l'étiquette correspond à `VERSION`, sans suffixe `-dev`, que le commit est sur `master` et que sa CI a réussi. Il publie ensuite les images (`0.2.0`, `0.2` et `latest`) et crée la release GitHub. Ses notes sont celles de `docs/releases/v0.2.0.md`, à fusionner avant de poser l'étiquette ; sans ce fichier, elles sont tirées des pull requests fusionnées. Une préversion ne reçoit que sa propre étiquette d'image (`0.2.0-rc.1`) et est marquée comme telle sur GitHub.

Après la toute première publication, rendre publics les deux paquets une fois pour toutes (GitHub, _Packages_, réglages de chaque paquet, _Change visibility_). Sinon, les serveurs doivent d'abord se connecter avec `docker login ghcr.io`.

L'application répond sur `http://<hôte>/`. Pour activer le TLS automatique, il suffit de mettre un nom de domaine dans `TRAMEO_SITE_ADDRESS`.

Derrière un autre reverse proxy (Traefik, nginx…) qui termine le TLS : laisser `TRAMEO_SITE_ADDRESS=:80`, faire pointer le proxy vers le service `caddy` (port 80), et donner l'adresse ou le réseau du proxy dans `TRAMEO_TRUSTED_PROXIES`. Pour vérifier : se connecter, contrôler que le cookie `trameo_session` porte `Secure` et que les journaux de `api` ne signalent pas de requête en HTTP simple (voir [architecture, section 7.1](docs/architecture.md#71-container-deployment)).

Au premier démarrage, Trameo n'a aucun compte. Il écrit dans son journal un code de configuration ; l'écran d'accueil le demande pour créer le compte administrateur :

```bash
docker compose logs api | grep -i "setup code"
```

Les autres comptes se créent par lien d'invitation (menu du compte, « Administration »). Pour un mot de passe oublié : `docker compose exec api trameo reset-password <adresse>`.

## Développer

Prérequis : [uv](https://docs.astral.sh/uv/) (installe Python 3.15 et gère `.venv`), Node 26+, pnpm et Docker.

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
