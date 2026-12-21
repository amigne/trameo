# ADR 0032 — AI providers

- **Status**: accepted
- **Date**: 2026-12-06
- Prepares [amigne/trameo#18](https://github.com/amigne/trameo/issues/18). Counting usage in money: [amigne/trameo#76](https://github.com/amigne/trameo/issues/76).

## Context

People want AI help inside a workspace: a chatbot that knows the page they are on, then writing and editing pages, then images. Trameo is self-hosted and handles private notes, so the instance must decide who pays for which provider, what leaves the server and when, and it must never hand an API key to a browser. The editor is local-first (ADR 0001): an AI feature needs the network, the rest must not.

## Decision

### Providers

- **One interface on the server** (`ai` module), with one adapter per API family:
  - `anthropic` (Claude), `openai` (ChatGPT), `gemini` (Google): their own adapter each, since their message formats, streaming and image APIs differ;
  - `openai_compatible`: any server that speaks the OpenAI chat format. **Mistral** and **DeepSeek** are offered as providers of their own, with their base URL filled in; **self-hosted** models (Qwen, Llama… served by Ollama, vLLM, LM Studio and the like) use it with a URL given by whoever adds the key, and the key may be empty.
  - A provider served through `openai_compatible` can get an adapter of its own later, when a feature needs it.
- An adapter does three things: `stream_chat` (messages in, text deltas and token counts out), `generate_image` (prompt in, image bytes out), `list_models`.
- **Models declare their capabilities**: text, image input, image generation, context size. Trameo ships defaults for well-known models; the administrator can correct them and declare a model the list does not know (self-hosted). A feature only offers the models that can do it, so a provider without image generation is never offered for images.
- The administrator chooses the **allowed models** per provider (all by default) and a **default model per feature** (chat, write, edit, image). Owners and people choose among the allowed models when they use their own key.

### Keys: three levels

| Level         | Added by                 | Seen by           | Usable by                                     | Where                       |
| ------------- | ------------------------ | ----------------- | --------------------------------------------- | --------------------------- |
| **global**    | an administrator         | administrators    | the roles the administrator allows            | every workspace             |
| **workspace** | the owner of a workspace | its owners        | the roles the owner allows, in that workspace | that workspace              |
| **personal**  | any account              | that account only | that account only                             | every workspace it can read |

- Each level can hold **several keys**, one or more per provider.
- A **workspace key lives with its author's owner role** (#122): it is used only while the account that added it is an owner of the workspace, so that a demoted or removed owner can no longer have the members' requests sent where they chose. Every owner sees the workspace keys, their usage and who added them, and can delete them; only the owner who added a key changes it (secret, URL, roles, models, quota).
- **Who may use a key** is a set of roles (ADR 0006: `owner`, `editor`, `commenter`, `viewer`), chosen by whoever added it; by default `owner` and `editor`. The role counted is the person's role in the workspace where the AI is used. The AI still acts with the person's rights (below): a viewer allowed to use a key can ask the chatbot, never change a page.
- **Which key is used**: the administrator sets the order of the levels for the instance, `personal → workspace → global` by default. Trameo takes the first key, in that order, that the person may use and whose provider has an allowed model for the feature. The person can pick another usable key for a request; the choice is remembered per feature on that device.
- **When the administrator changes the order**, every account that added a workspace or personal key gets an in-app notification (kind `ai_key_order`, in the `notifications` table of ADR 0031, without page or thread).
- **A key is never sent back to a browser**, not even to the account that added it. The interface shows that a key exists, its provider, label, model list and last four characters; it can be replaced or deleted. Keys are never logged.
- **Quotas** (second step, #81): tokens per person and per day, week or month, set by the administrator on global keys and by the owner who added a workspace key; personal keys have none. They are read from the usage table below, over calendar periods in UTC (weeks from Monday). A request is accepted while the person has tokens left on the key, so the one that crosses the quota is completed. Since usage is recorded when a request ends, requests in flight are counted per person and key (in memory, one API process): beside requests already in flight, a new one needs 8,000 tokens left for each of them (#123), which bounds the overshoot of parallel requests; then the next usable key is taken, and a request asking for that key is refused until the period ends. Each person sees what is left on the keys they can use.

### Encryption

- **A master key in the environment**, `TRAMEO_AI_KEY` (32 random bytes, base64), set in `.env`. `trameo generate-ai-key` prints a new one.
  - _Since 0.1.2_: the key is called `TRAMEO_SECRETS_KEY` (`_PREVIOUS` for rotation), with the commands `trameo generate-secrets-key` and `trameo rotate-secrets-key`. The former names still work until 0.3.0, with a warning in the logs. _Since 0.3.5_ (#558): they are no longer read; set, they stop the start with the name to use instead. The encryption code lives in `trameo.core.crypto`; a new kind of secret starts its associated data with its purpose (`notification-channel:<id>`), so that a ciphertext made for one purpose never decrypts for another. From 0.2.0 it encrypts every secret stored by the server, not only the AI keys.
- Each API key is encrypted with **AES-256-GCM** (`cryptography`), with a random nonce, and the row id, level and owner as associated data: a ciphertext copied onto another row does not decrypt.
- Each ciphertext records the id of the master key that made it. **Rotation**: put the new key in `TRAMEO_AI_KEY` and the old one in `TRAMEO_AI_KEY_PREVIOUS`, restart, then run `trameo rotate-ai-key`, which re-encrypts every key; the old key can then be removed.
  - _Since 0.3.5_ (#547): `trameo rotate-secrets-key` re-encrypts every secret the server stores, whichever module keeps it: AI keys, MCP servers, the secret settings of automations and those of notification channels. It reports, per store, what it encrypted again and what it could not read; the old key can be removed once nothing is left unreadable. Notification channel secrets are sealed with the context `notification-channel:<channel id>`; those sealed before 0.3.5 with their kind instead are still read, and sealed again by the rotation. The Web Push key pair is derived from the master key: a rotation ends every push subscription, and members turn push notifications on again on each device. `TRAMEO_SMTP_PASSWORD` is kept as a secret value in the settings, never shown in logs or errors.
- **Without `TRAMEO_AI_KEY`**, the server starts with AI unavailable, and the administration page says why. Keys whose master key is gone cannot be read: they are shown as such and must be entered again.
- Backups (ADR 0012) hold the ciphertexts only. Restoring them needs the same master key, which is kept with the `.env`, not in the backup.

### Turning AI off

- An administrator can turn AI off **for the whole instance**.
- The owner of a workspace can turn it off **in that workspace**, for every level, personal and global keys included: nothing of that workspace is then sent to any provider.
- AI is on by default wherever a usable key exists.

### Custom endpoints and server-side requests

- A custom base URL (self-hosted model, other OpenAI-compatible server) can be given at **all three levels**. The administrator can withdraw that right from owners, from people, or from both.
- Requests to a provider are made **by the server**. To keep a URL given by an owner or a person from reaching internal services (database, administration pages, cloud metadata):
  - only `http` and `https`; no redirects followed;
  - the host is resolved and the request is refused if an address is loopback, private, link-local, unique-local, multicast or a cloud metadata address. The connection is made to the address that was checked, so the name cannot point elsewhere after the check;
  - the administrator can allow given hosts or networks (a self-hosted model on the local network), in the administration page;
  - error bodies from the provider are not passed to the browser, only a short reason (status, timeout, refused).
- URLs given by administrators are not restricted.
- A model running on a person's own computer (`localhost`) is not reachable this way: the server makes the call, so the model must be reachable from the server.

### Requests, context and privacy

- Nothing is sent without an **explicit action** of the person (a message sent, a button pressed).
- The browser calls `POST /api/v1/ai/...` with the page and, for edits, the selection. **The server reads the content itself**, through the same rights as the sync (ADR 0006): it never trusts content sent by the browser for pages, and never reads a page the person cannot.
- **Chatbot context**, until semantic search exists: the current page and its child pages (all levels below it) that the person can read, as Markdown (ADR 0029), cut to fit the model's context. Nothing else of the workspace. With semantic search turned on, the passages of the workspace closest to the question are added ([ADR 0033](0033-semantic-search.md)).
- **What is sent is shown**: by default a discreet indicator lists the pages (and the selection) a request includes; a person can choose, in their preferences, to confirm every request instead.
- Answers are **streamed** to the browser (server-sent events over `fetch`).
- **Language**: the prompts ask for answers in the person's interface language (ADR 0027), unless the person asks otherwise in the request.
- Prompt templates are part of the server code, in English, and versioned with it. They cannot be edited from the interface in this version.
- Prompts and answers are never logged; logs keep the request metadata (account, workspace, provider, model, feature, tokens, duration, outcome).

### Writing into pages: proposals

- **The server never writes page documents for the AI.** It streams text (Markdown) to the browser.
- The editor shows the answer as a **proposal**, drawn with decorations and widgets and never written to the Yjs document: added text highlighted, removed text struck through, with **Accept** and **Reject**. Other people see nothing until it is accepted.
- **Accept** applies the change automatically, as one transaction of the person's editor: it is an ordinary edit of that person, in their undo history, counted as their edit everywhere (ADR 0022). The blocks come with the end of the stream, turned from the Markdown by the converter of the Markdown import (ADR 0010), so an answer gives the same blocks as an imported file; the server still writes nothing to the page. **Reject** drops it. A proposal is lost if the page is closed before a choice.
- **Inserting a chat answer** (#132): the chat still only reads. Under an answer, **Insert into the page** sends the answer back to the server (`POST /ai/answer-blocks`), which turns it into blocks with the converter of the Markdown import, as for writing; no provider is called and no usage is counted. The browser shows the blocks as a proposal that cannot be refined: it replaces an empty page, or goes after the top-level block where the caret last was, else at the end. The chat prompt tells the model to point to these features instead of pretending to write.
- **Refining by conversation** (#131): under a ready proposal (page or text, not image), the person can ask for a change. The browser sends the first request again with the earlier proposals (Markdown) and the remark on each, in `turns`; the model rewrites from the last proposal. The earlier turns are cut to fit like the chat history, the first request, last proposal and last remark always kept, and room is left for an answer as long as the last proposal. Each turn is a request of its own in `ai_usage` and the quotas. The versions live in the browser only and can be browsed; **Accept** inserts the one shown. Nothing is stored on the server.
- The person stays responsible for the content: the AI suggests, the person decides. Nothing marks accepted text as written by AI.
- **Images**: the server generates the image, stores it as a workspace file (ADR 0008) and the editor proposes an image block. A rejected image is a file no block uses, removed after the files grace period.

### Chat history

- Conversations are stored on the server (`ai_conversations`, `ai_messages`), per account and workspace. **Only their author can read them**; no API gives them to anyone else, administrators included.
- **Retention** set by the administrator: 12 months by default, `0` keeps them forever. A nightly job removes older messages and empty conversations. Removing a workspace removes its conversations with it.
- They are in the backups (ADR 0012) like the other tables. They are not part of workspace exports (ADR 0029) nor of the mirror.

### Usage

- Each request writes a row in `ai_usage`: account, workspace, key, level, provider, model, feature, input and output tokens, images, date.
- An administrator sees the usage of global keys; every owner of the workspace sees the usage of its workspace keys per person; each person sees their own. Usage is counted in **tokens**; money is #76.

### Offline

- The AI controls are disabled offline, with a short reason. The editor, proposals already accepted and the rest of Trameo are unaffected.

### Delivery order

1. Keys, providers, administration, chatbot (this ADR).
2. Writing new pages from a prompt.
3. Editing a selection or a page, with proposals.
4. Images.
5. Quotas per period.

## Consequences

- A new dependency, `cryptography`, and a new secret to keep with `.env`: losing it means entering the keys again, nothing else.
- Every AI request goes through the server, which reads the pages itself: the server needs outgoing network access to the providers.
- Proposals live in one browser only: two people cannot review the same proposal.
- Adding a provider that speaks the OpenAI format costs a preset, not an adapter.

## Rejected options

- **Keys in the browser**, with the browser calling the provider: the key would leak to every member, and rights, usage and the off switches could not be enforced.
- **The server writing the AI's changes into the page document**: the person's undo would not see them, other people would see unreviewed text, and the change would not be the person's own edit.
- **Proposals stored in the page document** (suggestion marks): every member would see and sync them, and a forgotten proposal would stay in the page.
- **An external gateway** (a separate proxy service handling all providers): one more service to run and secure on every instance, for what a few adapters do.
- **A master key stored in the database**: a backup or a database dump would then be enough to read every key.
- **Allowing any URL for everybody**: any member could make the server call internal addresses.
