# API

Scripts and other applications use Trameo through its API: they list the pages of a workspace, read and write pages as Markdown, set properties, add database rows, send files and search.

## Getting started

1. Create an [API token](getting-started.md#api-tokens): **Read and write** to change pages, **Read only** otherwise.
2. Send it with each request, in the `Authorization: Bearer <token>` header.

The token acts with your rights, in the workspaces it reaches. Its changes show in the [page history](history.md) as yours, and can be undone there.

The reference of the API, an OpenAPI document, is published with each version of Trameo (`trameo-openapi.json`). It can be opened in any OpenAPI viewer.

![The API tokens of an account](images/account-tokens.png)

## Examples

With `TRAMEO` the address of the server and `TOKEN` the token:

List your workspaces, then the pages of one of them:

```bash
curl -H "Authorization: Bearer $TOKEN" "$TRAMEO/api/v1/workspaces"
curl -H "Authorization: Bearer $TOKEN" "$TRAMEO/api/v1/workspaces/<workspace>/pages"
```

Read a page as Markdown:

```bash
curl -H "Authorization: Bearer $TOKEN" "$TRAMEO/api/v1/pages/<page>/markdown"
```

Create a page from Markdown, in a folder, with a property value:

```bash
curl -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  "$TRAMEO/api/v1/workspaces/<workspace>/pages" \
  -d '{"title": "Release notes", "parent_id": "<folder>", "markdown": "## Changes\n\n- [ ] Tag", "properties": {"Status": "Draft"}}'
```

Add text at the end of a page (`"mode": "replace"` replaces its content):

```bash
curl -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  "$TRAMEO/api/v1/pages/<page>/content" -d '{"markdown": "Done **today**."}'
```

Change a property:

```bash
curl -X PATCH -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  "$TRAMEO/api/v1/pages/<page>/properties" -d '{"values": {"Status": "Done"}}'
```

## What the API covers

- Workspaces, and the tree of a workspace: pages, folders, databases, with their tags; the [templates](templates.md) of a workspace, and its [AI guidelines](ai-assistant.md#ai-guidelines).
- Pages read as Markdown; pages created from Markdown, optionally from a template; Markdown added at the end of a page or in place of its content, or in the section under one of its headings. `[[Title]]` links to the pages of the workspace with that title, and `[label](/p/<id>)` to the page with that id.
- Moving a page under a folder or page, or to the root; adding and removing its tags by name.
- Property values of pages and database rows, by property name or id.
- [Databases](databases.md): reading one, adding, changing and removing rows, exporting as CSV.
- Tags, files (sending and reading), and [search](search.md), by words or by meaning.

## Conventions

- Errors: a JSON body with `detail` (a message), `code` (stable, for scripts) and `params`. 401: missing or invalid token; 403: not allowed (role, read-only token); 404: unknown, or not visible to you; 422: invalid input; 429: too many requests, try again after the delay of the `Retry-After` header.
- Lists return all their items; searches return at most `limit` results.
- Versions: within `/api/v1`, the operations of the reference keep their paths, parameters and fields; new optional parameters and new fields may appear. An operation that must change is first marked deprecated in the reference, and kept for at least two versions.

## AI tools (MCP)

AI tools that support the Model Context Protocol (desktop assistants, coding agents…) can search, read and write your workspaces. Give them the address `https://<your server>/api/mcp` and an [API token](getting-started.md#api-tokens):

- with a **Read only** token, the tool lists the workspaces and their pages, searches (by words or by meaning), reads pages and databases;
- with a **Read and write** token, it can also create pages, write in a page or in a section under a heading, set properties, move pages, set their tags and add database rows.

The tool also reads the [AI guidelines](ai-assistant.md#ai-guidelines) of your workspaces, and the list of their templates, so that it files and formats pages as they expect.

When it writes, the tool can link to another page of the workspace: `[[Title]]` for a page with that title, or `[label](/p/<id>)` for a page by its id. A link it cannot make — an unknown page, or one it may not read — is kept as written and listed among the result's warnings.

A tool can also offer your pages, databases and [AI guidelines](ai-assistant.md#ai-guidelines) as resources to attach to a conversation, and two ready-made prompts:

- “Summarise what Trameo knows about…”: searches your workspaces for a subject and summarises what their pages say, without changing anything;
- “Document this project in Trameo” (Read and write token): writes what is known about a project into Trameo, following the workspace's guidelines and templates.

For example, with Claude Code:

```bash
claude mcp add --transport http trameo https://notes.example.org/api/mcp --header "Authorization: Bearer $TOKEN"
```

Other tools take the same address and header in their settings, often in this form:

```json
{
  "mcpServers": {
    "trameo": {
      "type": "http",
      "url": "https://notes.example.org/api/mcp",
      "headers": { "Authorization": "Bearer trm_…" }
    }
  }
}
```

The tool acts with your rights, in the workspaces the token reaches; its changes show in the page history as yours.

The tool is an AI model: it reads only the pages that **All models** may read, and nothing of a workspace where AI is turned off (see [Keeping folders and pages away from AI](ai-assistant.md#keeping-folders-and-pages-away-from-ai)).

### Adding Trameo as a connector

Assistants that take a connector by its address (Claude, ChatGPT…) need no token: once the administrator has allowed [connected applications](administration.md#connected-applications), add a custom connector with the address `https://<your server>/api/mcp`. The assistant opens Trameo: sign in if needed, then choose the access and the workspaces, and click **Allow**. The access given to a connector works only through this address, not with the rest of the API.

![The consent page of a connector](images/oauth-consent.png)

The connection is listed in **My account** › **API tokens** as a **Connected application**: the assistant renews it by itself, until you revoke it or leave it unused for 30 days.

## Limits

- A token cannot manage tokens, the password, devices or the instance.
- Creating folders, comments, automations and workspace members are not part of the API.
- Requests made with one token are limited in number per minute.
- AI tools get tools only from Trameo, neither resources nor prompts.
