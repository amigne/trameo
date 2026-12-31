# ADR 0064 — HTML export

- **Status**: accepted
- **Date**: 2026-12-31
- Completes [ADR 0029](0029-workspace-markdown-export.md) and [ADR 0038](0038-server-pdf-export.md).

## Context

Notes must be readable by someone who has neither Trameo nor a Markdown editor (#101): a page, a folder or a whole workspace, in any browser, without a network.

## Decision

1. **Written by the server, block by block**, like the Markdown export: same worker, same tree of files, same rules for the attached files, `.html` in place of `.md`. Each block gives its HTML (`to_html` of its converter, module API 1.1). Having the web app draw the pages, as for a PDF, was set aside: it needs the optional rendering service, one browser per page, and leaves markup that only means something to the application.
2. **Each file stands alone.** Its style sheet is inside it. It runs no script: tabs are shown one under the other, and a collapsed block is a `<details>`. A content security policy forbids scripts, frames and forms, should a block ever let one through.
3. **Formulas become MathML**, which browsers draw themselves, through [latex2mathml](https://github.com/roniemartinez/latex2mathml): one small dependency, without any of its own. Only MathML elements and a list of attributes are kept from its answer. A formula it cannot read is shown as its source.
4. **A page, a folder or a database can be exported by whoever may read it**, with what is under it: they can already read it all. A whole workspace stays for its owners. Each person keeps one archive of a page at a time, and waits for three at most, so that readers cannot fill the disk.
5. **Links to a page left out go to the application**, at its public address. Without one (`TRAMEO_PUBLIC_URL` not set), they are written as text.
6. **A database shown in a page becomes a link to it**, as in Markdown. Its view may hide columns and rows; writing the table there would give away what the view hides.

## Consequences

- The export is for reading: Trameo does not import it.
- Drawings made by a script in the application (highlighted code, diagrams) are shown as their source.
- The icons drawn by the application are left out; emojis and images are kept.
