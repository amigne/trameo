# syntax=docker/dockerfile:1
# Frontend compilé, servi par Caddy, qui fait aussi proxy vers l'API.
# Contexte de build : la racine du dépôt.

FROM node:22-slim AS build
RUN npm install --global pnpm@12.14.0
WORKDIR /repo
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml .pnpmfile.cjs tsconfig.base.json ./
COPY apps/web/package.json apps/web/
# Un paquet ajouté dans packages/ doit aussi être ajouté ici.
COPY packages/ui/package.json packages/ui/
COPY packages/api-client/package.json packages/api-client/
COPY packages/sync/package.json packages/sync/
COPY packages/editor/package.json packages/editor/
COPY packages/workspace/package.json packages/workspace/
COPY packages/blocks-core/package.json packages/blocks-core/
# Modules de blocs livrés avec Trameo (un dossier par module).
COPY extensions/progress/package.json extensions/progress/
RUN --mount=type=cache,target=/root/.local/share/pnpm/store \
    pnpm install --frozen-lockfile
COPY apps/web apps/web
COPY packages packages
COPY extensions extensions
RUN pnpm --filter @trameo/web build

FROM caddy:2
COPY deploy/Caddyfile /etc/caddy/Caddyfile
COPY --from=build /repo/apps/web/dist /srv
