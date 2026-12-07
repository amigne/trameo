# syntax=docker/dockerfile:1
# Built frontend, served by Caddy, which also proxies to the API.
# Build context: the root of the repository.

FROM node:22-slim AS build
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
# Block modules shipped with Trameo (one folder per module).
COPY extensions/progress/package.json extensions/progress/
RUN --mount=type=cache,target=/root/.local/share/pnpm/store \
    pnpm install --frozen-lockfile
COPY apps/web apps/web
COPY packages packages
COPY extensions extensions
# Shown in the About window (#151): the context has no .git, so they come from outside.
ARG TRAMEO_BUILD_COMMIT=""
ARG TRAMEO_BUILD_RELEASE=""
RUN pnpm --filter @trameo/web build

FROM caddy:2
COPY deploy/Caddyfile /etc/caddy/Caddyfile
COPY --from=build /repo/apps/web/dist /srv
