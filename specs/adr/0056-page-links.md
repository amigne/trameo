# ADR 0056 — Links between pages

- **Status**: accepted
- **Date**: 2026-12-17
- Implements [amigne/trameo#98](https://github.com/amigne/trameo/issues/98). Builds on [ADR 0009](0009-rich-text-blocks.md) (links to a page), [ADR 0021](0021-search.md) (projection read from the documents), [ADR 0030](0030-block-links.md) (links to a block).

## Context

A page shows nothing of the pages that link to it, nor gathers the pages it links to. The links live in the pages' Yjs documents (link nodes, link marks) and in the relation properties (#318): finding the pages linking to one would mean reading every document of the workspace. `docs/architecture.md` planned a `page_links` projection in the empty `links` module.

## Decision

1. **What is a link**:
   - a **content link**: a page link node (`pageLink`) or a link mark to an address of the application (`/p/<page>`, relative or absolute), in a page's content. A link to a block or a heading (`/p/<page>#<anchor>`) is a link to its page;
   - a **relation link**: a value of a relation property, on an ordinary page (root document) or on a database row (database document). Reverse relations and rollups are computed from relations: they are not links.
   - A link to the page itself is ignored. A page linked several times is kept once per kind: the content link with the text of the block holding its first occurrence (about 160 characters around the link).
2. **A projection** (`page_links`, migration `0008_scratchpad_and_links`), like the search index: one row per source, target and kind, with the excerpt. The documents module reads the documents (`documents/page_links.py`, pure functions); the links module stores and queries (`LinkService`) and follows the changes (`LinkProjector`), the readers being injected at startup, as for search.
3. **One set of links per document read** (its _origin_: a page for its content and the relations of its rows, a workspace for the relations of its pages in the root document), replaced in one go 2 seconds after the last change of the document. `page_link_origins` remembers which documents were read: at startup and after each projection of a tree, the documents never read (every page when the projection is added, new, imported or restored pages) are read from the store.
4. **Filtering when reading**: `GET /api/v1/pages/{id}/links` gives `incoming` (pages linking to the page) and `outgoing` (pages it links to), each item `{page_id, title, icon, kind, excerpt}`, by title (case ignored) then id. Only pages of the page's workspace outside the trash, from the `pages` projection: what the stored links say about a page since moved, deleted or trashed does not matter. A page linked by its content and by a relation is listed once for each: the client shows or hides relation links. Whoever cannot read the page gets a 404.
5. **Not in the public API**: the operation is not promised stable to scripts (#213).

## Consequences

- A link written in the last seconds is missing from the lists for a moment.
- Links inside the content of a synced block (ADR 0028) belong to the synced content, not to the pages showing it: they are not listed. _Changed by the second amendment._
- Titles come from the tree projection: the list shows the current title of each page, not the text of the link.
- The projection is rebuilt by emptying `page_link_origins`: the next startup reads every document again.

## Amendment (2026-12-17): graph of a workspace

The graph view ([amigne/trameo#105](https://github.com/amigne/trameo/issues/105)) reads the same projection for a whole workspace: `GET /api/v1/workspaces/{id}/graph` (`workspaceGraph`, not in the public API) gives `nodes` and `edges` in two queries.

- **Nodes**: every item of the tree (`pages` projection) outside the trash, linked or not, folders and databases included: `{id, title, icon, kind, parent_id, tags}`, `parent_id` being the effective parent and `tags` the ids of its tags (`page_tags`). A page under a trashed one is in the trash too. Contents of synced blocks are left out, and so are templates, known from the search index (`page_search.template`): a template made in the last seconds may show for a moment.
- **Edges**: `{source, target, kind}`, once per pair and kind, both ends among the nodes, links of a page to itself left out. Both ends are checked through `pages`, as for the linked pages.
- **Access**: whoever can read the workspace; 404 for anyone else, as the other workspace endpoints.

## Amendment (2026-12-31): links in synced blocks

A link written in a synced block ([ADR 0028](0028-synced-blocks.md)) counts for **each page that shows the block**, directly or inside another synced block ([amigne/trameo#446](https://github.com/amigne/trameo/issues/446)): a reader sees it in each of them.

- The links of a synced content stay stored once, with the content as their source. They are given to the pages showing it **when reading**, from `page_search.synced_ids`: adding or removing a place changes the lists without writing any link again.
- The linked pages mark them (`synced: true`); a link written in the page itself comes first, and its excerpt is the one kept. A page that shows a block linking to it does not link to itself.
- The graph, the broken links and the pages without links (clean-up) follow the same rule.
- The catch-up reads the synced contents too: those of an existing installation are read at the first start.

Rejected: copying the links of a content to each page showing it, which would have to be rewritten at every change of the content or of a page.
