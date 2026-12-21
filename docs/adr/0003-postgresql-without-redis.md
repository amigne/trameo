# ADR 0003 — PostgreSQL 19 as the only infrastructure dependency

- **Status**: accepted
- **Date**: 2026-11-28

## Context

The server needs to store relational data, a full-text search, a background task queue and an event channel between processes. Every added service (Redis, Elasticsearch, RabbitMQ…) must be deployed, backed up and updated by the people who host Trameo.

## Decision

In V1, **PostgreSQL 19** covers all these needs:

| Need                             | Means in PostgreSQL                                         |
| -------------------------------- | ----------------------------------------------------------- |
| Data                             | Relational tables, Alembic migrations                       |
| Full-text search                 | `tsvector` (`french` configuration + `unaccent`), `pg_trgm` |
| Task queue, scheduled tasks      | `procrastinate` (`SELECT … FOR UPDATE SKIP LOCKED`)         |
| Events between modules           | _outbox_ table and `LISTEN/NOTIFY`                          |
| Sync broadcast between instances | `LISTEN/NOTIFY` per document                                |
| Semantic search (phase 3)        | `pgvector`                                                  |

The `docker-compose.yml` file holds all the dependencies. If an extra service becomes necessary later, it will be added there, in an optional Compose profile if needed.

## Consequences

- A single database to back up and restore, and the automatically tested backup covers all the data.
- Events and tasks are transactional with the data, with no possible loss between two systems.
- `LISTEN/NOTIFY` and the queue in Postgres have throughput limits. They are more than enough for self-hosted use. This must be measured before large-scale collaboration.

## Rejected options

- **Redis** for the queue and broadcast: one more service to operate, and consistency with the data that is not transactional. To be reconsidered if `LISTEN/NOTIFY` becomes a bottleneck.
- **Elasticsearch or Meilisearch**: richer search, but heavy to host. Search in Postgres is enough for phase 1.
