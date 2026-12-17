# ADR 0053 — Scratchpad

- **Status**: accepted
- **Date**: 2026-12-17
- Implements [amigne/trameo#413](https://github.com/amigne/trameo/issues/413). Builds on [ADR 0025](0025-folder-columns-and-journal.md) (journal day in a root entry), [ADR 0052](0052-move-pages-to-another-workspace.md) (moving pages to another workspace).

## Context

Notes written in a hurry need a place outside the tree of pages, a lifetime, and a reminder until they are sorted out: deleted, filed somewhere, or postponed. They are personal, reachable whichever workspace is open, and work offline like any page.

## Decision

1. **A note is an ordinary page** of the personal workspace, at the root, whose root entry holds `scratchpad: "YYYY-MM-DD"`, its reminder day. No folder or new document kind: the editor, search, trash and sync work unchanged. The tree leaves notes out of the root's children and lists them apart (`TreeSnapshot.scratchpad`, the most recent first); a note in the trash is listed there, and comes back to the scratchpad when restored.
2. **Lifetime per note**: the reminder day is set when the note is created (today plus the lifetime, 1 to 31 days, 7 by default, `preferences.scratchpad_days`). Postponing rewrites it, from tomorrow to 31 days ahead.
3. **Filing a note** deletes the key and sets the creation date to now: it becomes an ordinary page. Within the workspace it is a move (`fileNote`); to another workspace it is a server move (ADR 0052), which never carries the key. A note is never copied to another workspace.
4. **Reminders on the server**: the projection keeps the day in `pages.scratchpad_at` (only for root entries, partial index). The review reminders loop also notifies the personal workspace's owner of each note past its day (`pages.scratchpad_overdue`), once per note and per day (`dedup_key = <note>:<day>`), until the note is deleted, filed or postponed. No digest: one notification per note.
5. **No comments, history, watchers, review date nor subpages** on a note: the page view hides them.

## Consequences

- A note whose key survives under a parent (an older client moved it) is an ordinary page: neither listed nor reminded.
- Older clients show notes as ordinary root pages of the personal workspace.
- The reminder follows the server's day, as review reminders do.
