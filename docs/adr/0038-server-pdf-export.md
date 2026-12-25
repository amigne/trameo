# ADR 0038 — PDF made by the server

- **Status**: accepted
- **Date**: 2026-12-10
- Implements [amigne/trameo#2](https://github.com/amigne/trameo/issues/2).

## Context

Until 0.1.1, **Export as PDF (print)** opens the browser's print window: the result depends on the browser and its print dialog, mobile browsers handle it poorly, and the future native clients (#91, #92) have no print window to rely on. Some instances want a PDF downloaded in one click, the same for everyone. Others run on small machines and do not want a headless browser at all.

## Decision

### An optional rendering service

The server makes PDFs with [Gotenberg](https://gotenberg.dev) (a headless Chromium behind an HTTP API), started by the compose profile `pdf` (`docker compose --profile pdf up -d`). It is optional: without it, nothing changes. Its address is `TRAMEO_PDF_RENDERER_URL` (`http://gotenberg:3000` by default, empty to turn it off). Its health is probed on `/health` and remembered 30 s.

Gotenberg is locked down: its Chromium may only open `^http://caddy:8081/` (`--chromium-allow-list`), downloads from URLs, LibreOffice, PDF processing and webhooks are disabled, each render has its own browser context (no cookie or cache is kept), it has 1 GB of memory and a 90 s timeout.

### What Chromium prints

Chromium prints the real web client, not an HTML rewrite of the content: blocks, footnotes, tabs, math and the print style sheet are the ones of browser printing, so both paths give the same page.

- Caddy gets an internal listener `http://:8081`, not published, serving the same site as the public address. Chromium reaches the instance there whatever the public address and its TLS.
- `/print/<page id>` is a route of the web client that mounts no shell, no sync and no sign-in: it fetches `GET /api/v1/pages/{id}/print-content` (the page's ProseMirror JSON from its stored Yjs document, synced blocks replaced by their content, and the titles of linked pages), builds a read-only editor from it, and sets `window.trameoPrintReady = true` once the images and fonts are loaded. Gotenberg waits for that expression.
- The PDF shows the page as stored on the server: changes not yet sent from a device are not in it.

### Print tickets

Chromium is signed in with a **print ticket** sent as `Authorization: Bearer trp_…` (`extraHttpHeaders`): a random secret held in the API process's memory, valid 120 s, dropped as soon as the PDF is made. It acts as the requesting account, through the token scope of ADR 0037: read-only, and limited to the page's workspace. A ticket cannot ask for another PDF. Tickets are not stored: an API restart forgets them, and a render in progress fails.

The ticket lives in the process that asked for the PDF, and Chromium's requests may reach any API process: the compose deployment runs one API process. Several processes would need the tickets in PostgreSQL; this is left until it happens.

### One render at a time

Each API process renders one PDF at a time, with at most 4 requests waiting (503 `pdf_busy` beyond). A failed render answers 502 `pdf_failed`; the web client then falls back to the browser's print window.

### The administrator's choice

A new table `instance_settings` (one row, a JSONB value) holds the settings of the instance changed from the interface; the first one is `pdf_export`: `browser` (default) or `server`. **Administration → PDF export** sets it; `server` is refused (409 `pdf_renderer_unavailable`) while the service does not answer. `GET /api/v1/instance` announces the effective mode to signed-in accounts: `server` only while it is chosen and the service answers, so the page menu shows **Export as PDF** (download) or **Export as PDF (print)**. `GET /api/v1/pages/{id}/pdf` answers 409 `pdf_server_unavailable` otherwise.

## Consequences

- One more optional container (about 2.6 GB of image, up to 1 GB of memory while printing).
- The web client gains a route outside the application shell; the print style sheet now serves both paths.
- Migration `0006_tokens_and_settings` adds the table; later instance-wide settings go into its JSONB value without a migration.
- CI starts the compose stack with the `pdf` profile and checks a real PDF (`scripts/e2e/server-pdf.mjs`).
