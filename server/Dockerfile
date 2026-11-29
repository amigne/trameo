# syntax=docker/dockerfile:1
# Image unique du serveur Trameo : `trameo serve` (api) et `trameo worker`.
# Python et les dépendances sont installés par uv, comme en développement.

ARG UV_VERSION=0.13.10
FROM ghcr.io/astral-sh/uv:${UV_VERSION} AS uv

FROM debian:trixie-slim AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PYTHON_INSTALL_DIR=/opt/python \
    UV_PYTHON_PREFERENCE=only-managed \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy
WORKDIR /app

# 1. Python 3.15 (version lue dans .python-version)
COPY .python-version ./
RUN uv python install

# 2. Dépendances seules, pour profiter du cache tant que uv.lock ne change pas.
#    Les modules de blocs livrés dans extensions/ viennent du contexte « extensions »
#    (docker-compose.yml) ; uv les trouve en ../extensions, comme dans le dépôt.
COPY --from=extensions . /extensions
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --group modules --no-install-project --no-editable

# 3. Le paquet trameo lui-même
COPY README.md ./
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --group modules --no-editable

FROM debian:trixie-slim
RUN groupadd --system trameo && useradd --system --gid trameo --home /app trameo \
    && mkdir -p /data/files /data/mirror /data/backups && chown -R trameo:trameo /data
COPY --from=build /opt/python /opt/python
COPY --from=build /app/.venv /app/.venv
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1
WORKDIR /app
USER trameo
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=20s --retries=5 \
    CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/readyz', timeout=2).status == 200 else 1)"]
CMD ["trameo", "serve", "--migrate"]
