# ADR 0049 — Block migrations

- **Status**: accepted
- **Date**: 2026-12-13
- Implements [amigne/trameo#227](https://github.com/amigne/trameo/issues/227). Builds on [ADR 0005](0005-modules-de-blocs.md) (block modules, preservation of unknown blocks) and [ADR 0048](0048-module-api.md) (module API).

## Context

Blocks declared a `version`, but nothing read it. A module could only add attributes with a default value; renaming one, or changing what a value means, broke the pages written before. Modules installed at runtime (#108) will be updated more often than Trameo itself, by people who cannot rewrite every page.

## Decision

1. **The stored version.** A block carries the version of its shape in the `blockVersion` attribute; without it, a block is version 1. The attribute is declared on every module block in the editor, so that editing a block never drops it. New blocks of a type with migrations get the current version.
2. **Steps on attributes only.** A module declares `migrations[n]`, giving the attributes of a version n block at version n+1. A missing step means nothing stored changed. Steps do not change a block's type or content: in a shared Yjs document, two devices that open the same page migrate the same blocks; attribute writes give the same values and converge, while content written twice would be duplicated. A change of content needs a new block type.
3. **Written once by the client, read migrated by the server.** The editor migrates the page's Yjs content before reading it, in one transaction with its own origin, then the blocks that arrive later. The server never writes migrations: it applies them to the JSON before exports, search and the mirror. Both sides run the same steps, checked on the shared cases of `fixtures/blocks` (`migrated`).
4. **A newer block is kept.** A block whose version is above the installed module's is not converted by the module (it falls back to the unknown block conversion) and, in the editor, sits behind a notice: local changes to it are refused, deleting or moving it as a whole stays possible. Changes from other devices go through.
5. **A module whose steps are outside its versions is refused**, on both sides, like a module outside the API range.

## Consequences

- `getJSON()` of the editor shows `blockVersion: null` on blocks without a stored version, like `blockId`.
- A migration happens when a device with the new module opens the page; until then the stored block stays old, which only the converters see, migrated.
- Content migrations are left out; if a module needs one, it is designed with the duplication problem in mind (a deterministic block id, for example).
