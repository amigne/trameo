# syntax=docker/dockerfile:1
# Single image of the Trameo server: `trameo serve` (api) and `trameo worker`.
# Python and the dependencies are installed by uv, as in development.

# Base images pinned to a version and its digest (#293); Dependabot proposes updates.
FROM ghcr.io/astral-sh/uv:0.13.16@sha256:492bbd8e3e2c99944a4c1d7b27710e89394d969552b744997797029223094c09 AS uv

FROM debian:trixie-20261123-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0 AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PYTHON_INSTALL_DIR=/opt/python \
    UV_PYTHON_PREFERENCE=only-managed \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy
WORKDIR /app

# 1. Python 3.15 (version read from .python-version)
COPY .python-version ./
RUN uv python install

# 2. Dependencies alone, to use the cache as long as uv.lock does not change.
#    The block modules shipped in extensions/ come from the "extensions" context
#    (docker-compose.yml); uv finds them in ../extensions, as in the repository.
COPY --from=extensions . /extensions
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-default-groups --group modules --no-install-project --no-editable

# 3. The trameo package itself
COPY README.md ./
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-default-groups --group modules --no-editable

FROM debian:trixie-20261123-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0
# PostgreSQL client of the same major version as the server, for the backup
# (pg_dump, pg_restore; ADR 0012), from PostgreSQL's official repository.
ARG PG_MAJOR=19
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl \
    && install -d /usr/share/postgresql-common/pgdg \
    && curl -fsSL -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc \
        https://www.postgresql.org/media/keys/ACCC4CF8.asc \
    && echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt trixie-pgdg main" \
        > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update \
    && apt-get install -y --no-install-recommends postgresql-client-${PG_MAJOR} \
    && apt-get purge -y curl && apt-get autoremove -y \
    && rm -rf /var/lib/apt/lists/*
RUN groupadd --system trameo && useradd --system --gid trameo --home /app trameo \
    && mkdir -p /data/files /data/mirror /data/backups /data/modules && chown -R trameo:trameo /data
COPY --from=build /opt/python /opt/python
COPY --from=build /app/.venv /app/.venv
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    TRAMEO_BUILD_FILE=/app/build.json
WORKDIR /app
# Shown in the About window to signed-in accounts (#151, #236): the context has no .git,
# so they come from outside; the date is the one of this build.
ARG TRAMEO_BUILD_COMMIT=""
ARG TRAMEO_BUILD_RELEASE=""
RUN printf '{"commit": "%s", "release": "%s", "date": "%s"}\n' \
        "$TRAMEO_BUILD_COMMIT" "$TRAMEO_BUILD_RELEASE" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
        > /app/build.json
USER trameo
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=20s --retries=5 \
    CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/readyz', timeout=2).status == 200 else 1)"]
CMD ["trameo", "serve", "--migrate"]
