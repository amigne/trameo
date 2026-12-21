# trameo-block-progress

Example module for Trameo: a "progress bar" block with a label and a value from 0 to 100.
It is a model for writing your own blocks (see `docs/modules.md`).

- `src/`: the block in the browser (TipTap node, React view, entry of the "/" menu,
  conversion to Markdown). npm package `trameo-block-progress`.
- `python/`: the conversion on the server (Markdown export, text for search). Python
  package `trameo-block-progress`, loaded through the `trameo.blocks` entry point.

The cases of `fixtures/blocks/progression.json` check that both sides write the same
Markdown.
