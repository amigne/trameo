# ADR 0002 — Modular monolith for the server

- **Status**: accepted
- **Date**: 2026-11-28

## Context

Trameo is self-hosted, often on a single machine, and developed by a small team. Yet the architecture must be able to evolve over three phases (collaboration, AI, extensions) without being rewritten.

## Decision

The server is **a single Python package** (`trameo`), deployed as two processes from the same image: `api` (REST and WebSocket) and `worker` (background tasks). It is split into domain modules: `identity`, `workspaces`, `access`, `documents`, `sync`, `search`, `links`, `files`, `transfer`, `mirror`, `backup`, `plugins`, `jobs`.

The following rules are checked in CI by `import-linter`:

- `api` only calls the public services of the modules;
- a module never reads the tables of another module: it goes through that module's service or through an event;
- `core` and `db` depend on no domain module.

Modules communicate asynchronously through an _outbox_ table in PostgreSQL, which the worker consumes.

## Consequences

- A single application to deploy, observe and back up.
- Module boundaries are enforced by CI, not by the network. A module can become a separate service if a real need calls for it.
- These rules must be enforced: a workaround breaks CI.

## Rejected options

- **Microservices from the start**: a lot of operational complexity for a self-hosted application, with no benefit at this scale.
- **Monolith without boundaries**: fast at first, but the modules end up tangled. Phases 2 and 3 would become costly.
