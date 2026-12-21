# ADR 0005 — Block modules installed at build time

- **Status**: accepted
- **Date**: 2026-11-29

## Context

Trameo must not be limited to the blocks the project provides: a user must be able to add their own (a home automation sensor, a diagram, a progress tracker…) as modules. Three questions arise:

1. How does a module declare a block, and is it the same for the core blocks?
2. How is it installed: at build time, or live from the interface?
3. What happens to a block when a device or the server does not have the module that created it?

The third question is the riskiest. By default, `y-prosemirror` **deletes from the shared document** any node the editor schema does not know. A device without the module would therefore erase, for everyone, the blocks created elsewhere.

## Decision

**A single contract for all blocks.** A module (`TrameoModule`, in `@trameo/editor`) brings blocks, marks, their entries in the "/" menu and the formatting toolbar, and their conversion to Markdown and plain text. The core blocks (`@trameo/blocks-core`) are a module like any other, with no privilege. On the server, a `BlockModule` (`trameo.blocks`) declares the equivalent conversions in Python. The shared cases in `fixtures/blocks` check that client and server produce the same result.

**Installation at build time.** A module is an npm package and a Python package:

- on the web side, it is listed in `apps/web/src/modules.ts`;
- on the server side, the package is installed (`modules` group of `server/pyproject.toml`) and discovered through its `trameo.blocks` entry point.

The images are then rebuilt. A module's code is therefore reviewed, compiled and checked like the rest of the application.

**Preserving unknown blocks.** Before creating the editor, the page's Yjs fragment is analyzed. For each unknown node or mark, an "opaque" type of the same name is declared, which keeps its attributes and content: it shows as "block not supported here" and is never rewritten. If such a block arrives during editing, the editor switches to read-only, then is recreated with the completed schema (`enableContentCheck` prevents erasure in the meantime). On the server, the conversion of an unknown block takes the text of its children, or leaves a comment `<!-- trameo:type {attributes} -->`.

**Displayed text** ([ADR 0027](0027-internationalization.md)). The titles, descriptions and keywords of a module's entries stay in English in its definition (marked with `msg`) and are translated on display, in the module's namespace. The module provides its translations in `TrameoModule.messages`, registered when it loads. The "/" commands stay in English in every language.

## Consequences

- Adding a module requires rebuilding the images: nothing is installed from the interface for now.
- A module runs with the same rights as Trameo (in the browser as on the server). It must therefore be trusted like a dependency.
- A block's type is stored in the documents. Renaming it amounts to creating another block. Third-party module types are prefixed with the module name (`progressBar`).
- The blocks' `version` field is used for migrations ([ADR 0049](0049-block-migrations.md)).

## Rejected options

- **Live installation** (import maps, modules loaded from the server). It is more convenient, but it requires a trust model (signature, sandbox, permissions) and a stable API compatibility between versions. To be revisited in phase 3 on the basis of this same contract.
- **Allowlist of known blocks on the server, rejecting the others.** This would break local-first: a newer device could no longer write blocks the server does not know yet.
