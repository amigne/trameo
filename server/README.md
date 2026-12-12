# Serveur Trameo

Paquet Python `trameo` : API REST, synchro Yjs et tâches de fond. Voir [../docs/architecture.md](../docs/architecture.md).

Tout passe par [uv](https://docs.astral.sh/uv/) :

```bash
uv sync                      # installe Python 3.15 (.python-version) et crée .venv
uv run trameo migrate        # migre la base (TRAMEO_DATABASE_URL)
uv run trameo serve --reload # API sur http://localhost:8000
uv run trameo worker         # tâches de fond
uv run pytest                # tests (lance un PostgreSQL 19 dans Docker)
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run lint-imports
```

Un test bloqué plus de 300 secondes arrête la suite et affiche les piles des threads et des tâches asyncio, ainsi que les sessions PostgreSQL en attente d'un verrou. `TRAMEO_TEST_TIMEOUT` change ce délai (en secondes, `0` pour le désactiver).
