# Trameo server

Python package `trameo`: REST API, Yjs sync and background jobs. See [../docs/architecture.md](../docs/architecture.md).

Everything goes through [uv](https://docs.astral.sh/uv/):

```bash
uv sync                      # installs Python 3.15 (.python-version) and creates .venv
uv run trameo migrate        # migrates the database (TRAMEO_DATABASE_URL)
uv run trameo serve --reload # API on http://localhost:8000
uv run trameo worker         # background jobs
uv run pytest                # tests (starts a PostgreSQL 19 in Docker)
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run lint-imports
```

A test stuck for more than 300 seconds stops the suite and prints the stacks of the threads and asyncio tasks, and the PostgreSQL sessions waiting for a lock. `TRAMEO_TEST_TIMEOUT` changes that delay (in seconds, `0` to turn it off).
