# ADR 0037 — Notifications

- **Status**: accepted (first version: bell and e-mail channels, preferences grid, quiet hours, digests, retries and failing channels, tests)
- **Date**: 2026-12-10
- Implements [amigne/trameo#220](https://github.com/amigne/trameo/issues/220). Extends the in-app notifications of [ADR 0031](0031-comments.md).

## Context

The comments (ADR 0031) brought a bell in the sidebar and a `notifications` table, owned by the comments module, with three hard-coded kinds (`mention`, `reply`, `ai_key_order`). Version 0.2.0 adds many features that need to tell a member something: automations (#9) and their failures, invitations (#128), watched pages (#89), review dates (#113), scheduled agents (#97). They need more than the bell: e-mail now, then ntfy and other services (#221), Web Push (#222) and webhooks (#223), maybe channels added by extension modules later (#226).

Whatever sends a notification, **the member always has the last word**: per event type and per channel, the bell included, they accept all severities, some, or none. An automation never overrides that.

The server already has instance mail settings (`TRAMEO_SMTP_*`, used by the backup alerts, ADR 0012), a worker (procrastinate, ADR 0003) and a time zone in each account's preferences.

## Decision

### A module of its own

- A **`notifications` module** owns the tables, the event types, the channels and the delivery. The comments, AI and later the automations modules _emit_ notifications through it and no longer write the table themselves. The `notifications` table moves from the comments module to this one.
- Business modules are independent of each other: they do not import this module. They describe what happened with an `Event` (`trameo.core.notify`: event type, recipients, severity, actor, page, payload, group key, dedup key, suggested channels) and receive a `Notifier` from the composition root. `emit(conn, events)` runs in the caller's transaction, so a notification only exists if what caused it was committed; `kick()` then asks the worker to deliver. The module reads accounts and pages through a `Directory` given the same way.

### Event types

- An **event type** is declared in code by the module that emits it, in a registry (the same pattern as the block registry): a dotted id, its English label and description (the interface translates the known ones), how it is put into words (server catalog of ADR 0027, in the member's language), its default severity, whether it concerns a page, an optional grouping window, and its default preferences.
- First types: `comments.mention`, `comments.reply`, `ai.key_order` (the existing kinds, renamed by the migration), `notifications.channel_failing` and `notifications.test`. Later issues add theirs (`automations.failed`, `automations.notify`, `pages.changed`, `pages.review_due`, `workspaces.invitation`…).
- The registry is the extension point that the module API (#226) will expose; ids of external modules will be prefixed with `x.` like their slash commands.

### Severity

- Every notification has a **severity**: `low`, `normal`, `high`, `urgent`. The event type gives the default; an emitter may set another one (an automation's "Notify" action does).
- Channels that have priorities map them (ntfy: 2, 3, 4, 5). E-mail marks `urgent` in the subject only; it sets no priority header.
- Defaults of the first types: mention `normal`, reply `low`, AI key order `high`, channel failing `high`, test: the severity chosen by the member.

### Channels

- A **channel kind** is declared in a registry too: its id, the settings it needs (a schema; secret fields are encrypted with the instance master key, `TRAMEO_SECRETS_KEY`, ADR 0032), whether it supports digests, and a `send` function. #221 to #223 add kinds; #226 will let modules add theirs.
- A member's **channels** are rows (`notification_channels`): kind, name, settings, enabled, and a failure state. A member may have several channels of one kind (two ntfy topics, later).
- **Bell**: a channel like the others, filtered by severity like the others, but built in: every account has exactly one, which cannot be removed nor disabled (it can refuse every severity of every type).
- **E-mail**: every account has one e-mail channel, to the address of the account. Another address is not offered in this version (it would need a confirmation by e-mail first, so that nobody sends mail to someone else's address). It is available only when the instance has SMTP settings; without them the channel is shown as unavailable and nothing is queued for it.
- **Delivery mode** of a channel that supports digests (e-mail): `immediate`, `hourly` digest or `daily` digest at a time chosen by the member (default 08:00), in their time zone. In a digest channel, `urgent` notifications are still sent at once.

### Preferences

- A grid **event type × channel**; each cell holds the set of accepted severities (all, some, none). Stored per account in `notification_preferences` (account, event type, channel, accepted severities); a missing cell takes the event type's default for that kind of channel, so new types and new channels need no migration of the preferences.
- **Defaults**: the bell accepts every severity of every type; e-mail accepts `high` and `urgent`; other channels added later accept nothing until the member chooses. `notifications.channel_failing` cannot be refused on the bell (below).
- When an emitter suggests channels (`channels=`), the notification goes to the channels that are both suggested and accepted by the member, never to others. Suggesting channels can only narrow the delivery.

### Safeguards

- **No notification for one's own actions**: the actor is removed from the recipients.
- **Reading right**: a page notification is not made for someone who cannot read the page, and is checked again at delivery; one whose page has become unreadable is skipped, and not listed in the bell (as in ADR 0031).
- **Grouping**: an event type may declare a grouping window and the emitter a `group_key` (for example the page). While an unread notification with the same account, type and key is younger than the window, a new event updates it (count, last actor, date) instead of making a new one, and its deliveries are not sent twice: a delivery still pending is updated, a sent one is not repeated before the window ends. Comments do not group: each mention or reply is its own notification.
- **Quiet hours**: per account, off by default; a start and end time in the member's time zone. During them, deliveries on channels other than the bell wait until the end. `urgent` notifications go through unless the member chooses to hold them too. The bell is never delayed: it makes no noise.
- **Retries and failures**: deliveries are sent by the worker. A failed delivery is retried three times, after 1, 5 and 30 minutes, then marked failed. After three notifications in a row that failed on a channel, the channel is marked **failing**: the settings show it with the last error, and a `notifications.channel_failing` notification goes to the bell whatever the filters. A successful delivery or a test clears the state. Failures never stop the delivery on other channels.
- **Test**: from the settings, a member sends a test notification to one channel, at the severity they choose; it ignores the preferences and the quiet hours, and the result (sent, or the error) is shown at once.

### Storage

- `notifications`: id, account, event type, severity, page (optional), actor, payload (JSON: what the message needs, e.g. thread and comment ids, an excerpt), group key, count, created and updated dates, read date, `in_bell` (whether the bell accepted it when it was made). It keeps the unique (account, comment) rule of the comments as a unique (account, event type, dedup key).
- `notification_channels`: id, account, kind, name, settings (JSON, secret fields encrypted), enabled, delivery mode and digest time, failing since, consecutive failures, last error.
- `notification_preferences`: account, event type, channel, accepted severities (a small bit set).
- `notification_deliveries`: notification, channel, state (`pending`, `digest`, `sent`, `failed`, `skipped`), due date (quiet hours, retries, digest), attempts, last error, sent date.
- `notification_settings`: the quiet hours of an account (on or off, start, end, whether urgent ones go through). The time zone stays in the account's preferences.
- **Retention**: notifications are removed 90 days after they were made, with their deliveries.

### Delivery

- `emit` writes the notification and one delivery per accepted channel other than the bell; after commit, a worker job is queued for those due now.
- A periodic job (every minute) sends what has become due: ends of quiet hours, retries, digests. Digests gather the `digest` deliveries of a channel into one message. A worker takes its deliveries with a lease of ten minutes, so that several workers never send one twice and a crashed one is taken over.
- E-mail is sent with the instance SMTP settings (the code of the backup alerts is moved into a shared mail helper), in the member's language (EN/FR), as plain text and simple HTML. A link to the page needs the instance's public address: a new setting `TRAMEO_PUBLIC_URL`; without it, mails carry no links.

### API and interface

- `GET /api/v1/notifications` (bell: `in_bell` only, unreadable pages left out, with the unread count) and `POST /api/v1/notifications/read` stay; the response gains the event type, severity, count and payload.
- `GET /api/v1/notifications/settings`: event types, channel kinds, the member's channels, preferences grid, quiet hours. `PUT /api/v1/notifications/preferences` (cells of the grid; no severities given: back to the default), `PUT /api/v1/notifications/quiet-hours`, `PATCH /api/v1/notifications/channels/{id}` (on or off, delivery mode, digest time), `POST /api/v1/notifications/channels/{id}/test`. Adding and removing channels comes with the first kind that is not built in (#221), with its secret settings.
- A **Notifications** section in the account settings: the channels (state, delivery mode, test), the grid, the quiet hours. The bell shows a warning when a channel is failing.
- Like ADR 0031, all of this needs the network. The bell list is not kept offline.

## Consequences

- Every feature that informs a member goes through one place, which applies the member's choices; no feature can notify around them.
- New kinds of channels and new event types are added without touching the others nor migrating preferences.
- The migration renames the existing kinds, moves the table to the new module and creates the bell and e-mail channels lazily (on first use), not for every account at once.
- The worker becomes necessary for anything but the bell; it already is for backups and indexing.
- Mail to any other address than the account's, and the bell offline, are left for later.

## Rejected options

- **Keeping the bell as a separate list, outside the channels**: it would need its own filters, while the issue asks for the bell to be filtered by severity like any channel.
- **Preferences per event type only, the same on every channel**: a member could not keep urgent things on their phone and everything in the bell.
- **Writing a delivery row per channel, bell included**: the bell is the notification itself; a row would only repeat it.
- **Sending from the API process**: a slow SMTP server would slow the request, and a restart would lose what was not sent; the worker retries.
- **Rows created for every account and every channel at migration**: most accounts never change their preferences; defaults computed on read cost nothing.
