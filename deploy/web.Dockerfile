# syntax=docker/dockerfile:1
# Built frontend, served by Caddy, which also proxies to the API.
# Build context: the root of the repository.

# Base images pinned to a version and its digest (#293); Dependabot proposes updates.
FROM node:26.15.1-slim@sha256:a74d637856659a6f5bb7e8e815a0c9c0be1901711ae0d0279c1e8a53e8d0c27e AS build
RUN npm install --global pnpm@12.14.0
WORKDIR /repo
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml .pnpmfile.cjs tsconfig.base.json ./
COPY apps/web/package.json apps/web/
# A package added in packages/ must also be added here.
COPY packages/ui/package.json packages/ui/
COPY packages/api-client/package.json packages/api-client/
COPY packages/sync/package.json packages/sync/
COPY packages/editor/package.json packages/editor/
COPY packages/workspace/package.json packages/workspace/
COPY packages/blocks-core/package.json packages/blocks-core/
COPY packages/i18n/package.json packages/i18n/
COPY packages/module-api/package.json packages/module-api/
# Block modules shipped with Trameo (one folder per module).
COPY extensions/progress/package.json extensions/progress/
RUN --mount=type=cache,target=/root/.local/share/pnpm/store \
    pnpm install --frozen-lockfile
COPY apps/web apps/web
COPY packages packages
COPY extensions extensions
RUN pnpm --filter @trameo/web build \
    && find apps/web/dist -name '*.map' -delete

FROM caddy:2.11.9@sha256:ba5419d52b77fc3e52d78418342ed27f009d9d36dbae790d12a5dfbbde1b4ab7
COPY deploy/Caddyfile /etc/caddy/Caddyfile
COPY --from=build /repo/apps/web/dist /srv
