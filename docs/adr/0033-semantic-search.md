# ADR 0033 — Semantic search

- **Status**: accepted
- **Date**: 2026-12-07
- Implements [amigne/trameo#121](https://github.com/amigne/trameo/issues/121), the "search answers over the workspace" item of [amigne/trameo#18](https://github.com/amigne/trameo/issues/18). Builds on search ([ADR 0021](0021-search.md)), AI providers ([ADR 0032](0032-ai-providers.md)) and templates ([ADR 0026](0026-template-inheritance-and-variables.md)).

## Context

Search (ADR 0021) finds words: "end a contract" does not find "cancel a subscription". The chatbot (ADR 0032) reads the current page and its child pages only, so it cannot answer a question whose answer is elsewhere in the workspace. Both need pages found **by meaning**: embeddings of their text, compared with the embedding of the question.

The writing assistant also ignores the template a folder gives its new pages (ADR 0026): a page written by the AI in a "Meetings" folder does not look like the other meetings.

## Decision

### Storage: `pgvector` in the existing PostgreSQL

- The `vector` extension (pgvector) in the same database: no new service, the embeddings follow transactions, backups (ADR 0012) and the deletion of pages and workspaces through foreign keys. The PostgreSQL image becomes `pgvector/pgvector:<version>-pg19-trixie`, the official image plus the extension: same data directory, an existing volume is used as is.
- `page_embeddings`: one row per **chunk** of a page — page (foreign key on `pages`, cascade), chunk number, model, the chunk text, its `vector`, and a `tsvector` of the text computed by PostgreSQL (`trameo_fr`, ADR 0021) for the lexical half of the hybrid ranking.
- `page_embedding_sources`: per page, the model and a hash of the text it was embedded from. A page whose text or model differs from its row is embedded again; a page with the same text is never sent twice.
- The vector column has **no fixed dimension**: the dimension depends on the model chosen. Searches compare only rows of the current model, by **exact** cosine distance (no approximate index). A self-hosted workspace holds thousands to tens of thousands of chunks: an exact scan answers in well under a second and never misses a result because of a permission filter. An HNSW index on a cast to the model's dimension is the next step if instances outgrow it.

### What is indexed

- The text already extracted for search (ADR 0021, `page_search`): title, properties and tags, values of a database row, content (synced blocks included). Nothing is read from the documents again.
- Left out: trashed pages, templates, synced contents themselves (their text is in the pages that show them), pages of a deleted workspace, and every page of a workspace whose owner turned AI off (ADR 0032: nothing of that workspace is sent to a provider). Their rows are removed at the next pass.
- When per-folder AI privacy lands (#112), excluded folders are left out the same way, both from indexing and from the chatbot's context.

### Chunking

- The text of a page is cut into chunks of about **1,200 characters**, on paragraph, then line, then sentence boundaries, with an overlap of about 150 characters. Each chunk is embedded with the titles of the page's parents and of the page before it (`Services › AFFiNE › Installation\n\nchunk`), so that a passage keeps the subject of its page: many pages share a title ("Installation", "Notes"), their parents tell them apart. The parents are part of what a page is embedded from: moving or renaming a parent embeds its pages again. Passages are given to the chatbot, and listed as sources, under the same name.
- A page gives at most **64 chunks**: the end of a very long page is not indexed by meaning (it still is by words).

### Embedding model

- Embeddings use the **AI keys already configured** (ADR 0032). Adapters gain `embed` (texts in, vectors and token counts out): OpenAI and every OpenAI-compatible server (Mistral, self-hosted models through Ollama, vLLM, LM Studio…) through `/embeddings`, Gemini through `batchEmbedContents`. Anthropic and DeepSeek offer no embeddings.
- **Voyage AI**, the embedding provider Anthropic recommends, is a provider of its own that serves embeddings only: it can only be an instance key (`ai_embedding_only` otherwise) and has no chat models. It lists no models: a key is proved by embedding one word with its cheapest model, and its known models (`voyage-4-large` first) are listed.
- Providers that tell passages from questions are told which a text is: `input_type` `document` or `query` for Voyage, `taskType` `RETRIEVAL_DOCUMENT` or `RETRIEVAL_QUERY` for Gemini.
- Embedding models were left out of the model lists; they are now listed with an `embedding` capability (told from the name, or from `embedContent` for Gemini) and still never offered for chat.
- An **administrator chooses** the embedding model, on a **global key**: the index is shared by every member of a workspace, so it must be computed with one model for the whole instance. The dimension is whatever the model returns.
- **Indexing is off until a model is chosen.** It sends the text of every page to the provider without any explicit action of a person, unlike the rest of AI (ADR 0032): this is a choice the administrator makes for the instance. It can be turned off again, which keeps the index but stops updates and searches by meaning; removing the model removes the index.
- **Changing the model** re-indexes everything in the background: rows of the old model are no longer searched, pages are embedded again a batch at a time, and semantic results come back as they are. Lexical search is unaffected meanwhile.

### Keeping it up to date: the `worker`

- A periodic job `trameo.semantic_index` (every minute, one at a time) compares `page_search` with `page_embedding_sources` and embeds the pages that changed, a batch at a time, for at most about 20 seconds per run (the worker runs one job at a time: exports and backups do not wait longer). Creating, editing, moving (the workspace of a page is read at search time), trashing and deleting a page are all caught this way: typing is grouped for free, and the API never waits for a provider.
- A provider error stops the run; the next run tries again. Each page is stored as soon as all its chunks are embedded, so a refusal in the middle of a batch keeps the pages before it.
- **Rate limits**: a provider that refuses the first call of a run for its rate limit (often tokens per minute, as on a free account) gets calls of half as many texts from the next run on, down to one; a run without refusal lets them grow back, up to 32. A refusal later in a run only stops it. Indexing then goes as fast as the account allows, without any setting. The worker keeps the vectors received for pages not stored yet (a few hundred, in memory): a page longer than what the provider accepts in a minute is embedded over several runs, and no text is sent, nor paid, twice.

### Usage and quotas

- Every embedding call writes a row in `ai_usage` with feature `embed`. Indexing has no person: its rows have no account and are shown to the administrator as "indexing" in the usage of the key; per-person quotas (#81) do not limit it.
- The embedding of a question (chatbot, search) is a request of that person on the embedding key: it counts against their quota of that key. When the quota is used up, or the call fails, the question falls back on the lexical half alone.

### Retrieving passages: hybrid ranking

- **Only pages the person can read**: the workspaces where they have a role (ADR 0006), filtered in the same query as the ranking, never after. Trash, templates and synced contents are left out at query time too, so a page trashed a second ago is never returned.
- Two lists of chunks: the closest by cosine distance to the question's embedding, and the best by full-text rank of the chunk's `tsvector` against the question's words (any word). They are merged by **reciprocal rank fusion** (`1 / (60 + rank)` summed over both lists): a chunk found by both comes first, no score scaling between the two methods is needed.

### The chatbot over the whole workspace

- When indexing is on, the context of a question (ADR 0032) is the current page and its child pages, as before, **plus the passages closest to the question** in the current workspace, outside those pages, up to a share of the model's context.
- Each passage is given with the id and title of its page; the prompt asks the model to cite the pages it used as Markdown links `[Title](page:<id>)`, which the chat panel opens as pages. The answer also lists its **sources**: the pages whose passages were sent, given by the server in the stream, whatever the model wrote.
- The discreet indicator of what is sent (ADR 0032) says that relevant passages of the workspace are added; the pages actually sent are listed with the answer.

### Search by meaning

- `GET /search/semantic` returns pages found by meaning, ranked by their best chunk, from the same hybrid query. The search palette asks for it once typing pauses, and shows its results **after** the lexical ones, under "Found by meaning", without the pages already listed.
- The embeddings of recent queries are kept in memory a few minutes, so that the same query does not cost twice.

### Templates in the context of writing

- When the assistant **writes a page** (ADR 0032), the template its location gives to new pages is sent with the request: the `defaultTemplate` of the parent folder, or of the parent database for a row (ADR 0026), its `{{PARENT}}` chain expanded, as Markdown. The prompt asks the model to follow its structure and fill it, and gives the values of `{{date}}`, `{{time}}`, `{{title}}` and `{{author}}`.
- The template is shown with the pages sent. When the proposal is accepted, the editor also gives the page the template's attributes (properties, tags, icon…), merged as when a template is applied (ADR 0017): the page ends up as if it had been created from the template, then filled.
- The chatbot gets the same template for the location of the current page (the template of its own new pages when it is a folder or a database, else the one of its parent), so that content drafted in a conversation follows it too.
- Templates are never retrieved as passages: they are not content of the workspace.

## Consequences

- The PostgreSQL image changes (pgvector), and the extension needs a superuser once (the `POSTGRES_USER` of the image is one). The migration says so clearly if the extension is missing.
- With indexing on, the text of every page of every workspace where AI is on leaves the server for the chosen provider, and costs tokens on its key. A self-hosted embedding model keeps it inside.
- The database grows by about 6 KB per chunk for a 1,536-dimension model.
- Semantic results lag a page's edits by a minute or so (plus the few seconds of the search index).

## Rejected options

- **A separate vector database** (Qdrant, Weaviate…): one more service to run, back up and secure, and the permission filter would have to be copied there.
- **An embedding model per workspace or per key level**: vectors of different models cannot be compared, the index would have to be split, and a person's personal key would index content others can read.
- **Embedding from the API process at each change**: the API would wait on providers and send every keystroke; the worker groups the changes and retries.
- **An approximate index (HNSW) from the start**: it needs a fixed dimension, and filtering by workspace after an approximate search loses results; not needed at the expected sizes.
- **Merging the scores** of both methods by weighted sum: the scales differ and drift with the model; rank fusion needs no tuning.
