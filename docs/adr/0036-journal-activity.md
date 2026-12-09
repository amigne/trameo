# ADR 0036 — Personal journal and activity of the day

- **Status**: accepted
- **Date**: 2026-12-08
- Implements [amigne/trameo#174](https://github.com/amigne/trameo/issues/174).

## Context

The journal ([ADR 0025](0025-folder-columns-and-journal.md)) created its **Journal** folder in the open workspace, shared ones included, and a day's page showed nothing of what its author had done that day. Page history ([ADR 0035](0035-page-history.md)) now records who sent each update and which entries it touched.

## Decision

### The journal lives in the personal workspace

**Today's journal** opens the day's page in the account's personal workspace, whichever workspace is open: from another one, the client leaves the open page, switches to the personal workspace and opens the day once its tree is there (home does not open its first page meanwhile). Journal folders already made in shared workspaces are left as they are and no longer receive new days.

### A calendar instead of a list

In the personal workspace, the journal's folder (`journalHome`) shows a calendar of the month in place of the list of its pages, and the sidebar no longer lists its day pages (any page whose `journal` is set); other pages put in the folder stay listed in both places. The folder offers no new page nor subfolder: its pages are the days. A day without a page creates it on click, from the folder's template, as **Today's journal** does. Journal folders of shared workspaces keep their ordinary list.

### Activity of the day: derived from the updates, not stored

`GET /api/v1/me/activity?start=&end=` (a day at most) reads the updates the account sent during the period (`DocStore.authored`, index on `doc_updates (author_id, created_at)`, migration `0005_history_and_activity`):

- an update of a page's own document **edits** it; one of a database's document edits the rows it touched;
- in the root document of a workspace, an entry touched as a whole (`*`) was **created**, or **deleted for good** when it is no longer in the tree; `trashedAt` touched on a page now in the trash means **deleted**; other fields (but the stamps, `order` and `parent`) mean **edited**;
- only pages of workspaces the account is still a member of are listed; synced blocks are left out.

The day is the device's: the client sends the bounds of its local day. The list is drawn under the page by the client, outside the editor: it is not part of the page's document, so it is neither synced as text nor exported.

Pages deleted for good make a single entry (`erased`: their number, their workspaces, the time of the last one) instead of one line each: emptying a trash would otherwise fill the day. A page the person moved to the trash that day and that is gone since keeps its own line too, marked `purged` and not opened: its title and icon are read from the root document as it was just before the removal (`DocStore.last_touch`, then `state_at`).

Opening a page from the list shows the person's changes of that day with the history preview (`/history/changes`, ADR 0035).

## Consequences

- Nothing new to store or keep in step: the activity is as complete as the history.
- A page created and edited the same day shows as created only.
- Changes made before page history existed have no author and are never listed.
