# AI assistant

Ask an AI model about the page you are reading and its subpages, or about the whole workspace: summarize them, find a piece of information, prepare what comes next. The assistant can also write a new page, rework your text or draw an image, which you review before keeping it. It works with an API key from a provider (Anthropic, OpenAI, Google Gemini, Mistral, DeepSeek) or with a self-hosted model. To use Trameo from Claude, ChatGPT or another assistant instead, see [Connecting Claude, ChatGPT and other AI tools](connect-ai-tools.md).

![The assistant answering a question about a page](images/assistant.png)

## Asking the assistant

On a page, click **Assistant** at the top right. The panel opens on the right of the page; it replaces the **Comments** panel if it was open.

Write your question, then click **Send** or press <kbd>Enter</kbd> (<kbd>Shift</kbd> + <kbd>Enter</kbd> starts a new line). The answer appears as it is written; **Stop** interrupts it. The assistant answers in the language of the interface, unless you ask it otherwise in your question.

When several keys can be used, **Key and model** chooses which one and which model answer; **Automatic** follows the order set by the administrator. Your choice is kept on this device.

## What is sent

Nothing leaves Trameo until you send a question. Above the question field, a line says what will be sent with it, for example **Sends: “Trip to Lisbon” and 2 subpages**: the question, the page you are on and its subpages, and the previous messages of the conversation. A long page or a page with many subpages may be cut to fit what the model can read.

When the administrator has turned on semantic search, the line also mentions the **passages of the workspace**: the passages of other pages of the workspace closest to your question are sent too (see [Answers from the whole workspace](#answers-from-the-whole-workspace)). When new pages at this place are made from a template, the line names it, and it is sent too.

To check each request before it leaves, tick **Confirm each request to the assistant, with the pages it sends** in **My account** › **AI assistant**. Each question then shows the provider, the model and the list of the pages, and waits for you to confirm.

## Answers from the whole workspace

When the administrator has turned on semantic search, the assistant also answers from the rest of the workspace: ask “how do I cancel the gym subscription?” from any page, and it finds the passages that talk about it, wherever they are.

![An answer with the pages it comes from](images/ai-sources.png)

- Under the answer, **Sources** lists the pages whose passages were sent with your question; click one to open it.
- In its answer, the assistant links the pages it used: click a link to open the page.
- Only pages you can read are ever used. Templates and the trash are left out.
- The passages come from the workspace you are in only.

## Inserting an answer into the page

The assistant of the panel does not change pages itself, but you can put one of its answers into the page you are on: under the answer, click **Insert into the page**. The answer appears in the page as a proposal:

- on an empty page, in place of its content;
- otherwise, below the paragraph where your cursor was in the page, or at the end of the page.

**Accept** inserts it, and you can undo it like any change; **Reject** drops it. Inserting an answer sends nothing more to the assistant and does not count in the quotas. The button is shown when you may change the page.

![An answer of the assistant shown in the page as a proposal](images/ai-insert.png)

If you ask the assistant to write or change the page, it points you to **Insert into the page**, **Write with the assistant…** (empty page), `/assistant` and **Edit with the assistant** (selected text). If you ask it for a database, its answer shows the database it proposes: **Insert into the page** creates it (see [Creating a database](#creating-a-database)).

## Conversations

Each question and its answer are kept in a conversation that only you can read, not even the owner of the workspace or the administrator. The menu at the top of the panel lists your conversations in this workspace and opens an earlier one; **New conversation** starts a fresh one, and **Delete this conversation** erases it.

Conversations are erased after a time set by the administrator (12 months unless they changed it).

## Writing a page

The assistant can write a page from a request: an outline, a draft, a list, a summary of other pages.

- On an empty page, click **Write with the assistant…** below the title.
- In the sidebar, open the menu of a page and choose **Write a subpage with the assistant…**: a new subpage opens with the request.

Describe what the page should contain, then click **Write** (or press <kbd>Ctrl</kbd> + <kbd>Enter</kbd>). When the page has a parent page, **Use the parent page and its subpages** sends them along, so that the assistant can build on them; untick it to send only your request.

When the folder or the database of the page gives a template to its new pages, the window names that template: the assistant writes the page with the headings and sections of that template, and fills in its date, time, title and author. When you accept, the page also takes the properties, tags and icon of the template, as if it had been created from it.

![Writing a page in a folder that has a template](images/ai-write-template.png)

The proposal appears below the title as it is written, highlighted; **Stop** interrupts it. Only you see it.

![A page proposed by the assistant, waiting to be accepted](images/ai-write.png)

- **Accept** puts the proposal into the page, as real blocks: headings, lists, tasks, tables. It is your own edit, which you can undo like any other, and you remain responsible for the content.
- **Reject** drops it, and the page stays as it was.

Writing a page needs the right to change pages in the workspace, and a key you may use there.

## Creating a database

Ask the assistant for a database, for example “a database to follow my reading: author, status, rating, date finished”, and it proposes a real Trameo database instead of a page of text.

- On an empty page, click **Write with the assistant…**, or choose **Write a subpage with the assistant…** in the sidebar, and describe the database.
- In the panel of the assistant, ask for a database, then click **Insert into the page** under the answer.

The proposal shows the name of the database, its columns with their type, a few sample rows when they help, and the view it opens with (a table, or for example a board grouped by status).

It can also propose [formula columns](databases.md#formula-columns) computed from the other columns, for example a “Total” equal to the price times the number of people: the sample rows show their results, or **Error** where a formula cannot give a value (hover over it to read why). Once created, they work like formulas entered by hand.

![A database proposed by the assistant, waiting to be created](images/ai-database.png)

- **Create the database** creates it as a subpage of the page, and shows it in the page where the proposal was. Its rows are pages like those of any database: you can then change its columns, views and rows.
- **Reject** drops it, and nothing is created.
- Under a proposal written from **Write with the assistant…**, **Ask for a change…** gives a new version, for example “add a rating column from 1 to 5” or “no sample rows”.

![The database created by the assistant, shown in the page](images/ai-database-created.png)

Limitations:

- The assistant does not fill in people or files.
- A board or a calendar cannot be grouped by a formula column: the database then opens as a table.
- It creates new databases only: it does not change an existing one.

## Editing text

The assistant can also change the text of a page: improve it, correct it, shorten it, translate it, turn it into a list or a table.

- Select a passage, then click **Edit with the assistant** in the formatting bar.
- For the whole page, type `/assistant` and choose **Edit the page with the assistant**, or choose **Edit the page with the assistant…** in the menu of the page.

Choose a change: **Improve the writing**, **Fix spelling and grammar**, **Make shorter**, **Make longer**, **More formal**, **More casual**, **Translate into English**, **Translate into French**, **Turn into a list**, **Turn into a table** or **Structure with headings**. You can also describe another change in your own words, then click **Edit**.

The passage is struck through and the proposal appears right after it, as it is written. Only you see it.

![A passage struck through, followed by the proposal of the assistant](images/ai-edit.png)

- **Accept** replaces the passage with the proposal, in one edit that you can undo.
- **Reject** drops it, and the text stays as it was.

If the passage changes before you accept, here or on another device, the proposal can no longer be accepted: **Ask again** sends the current text with the same request, or **Reject** drops it.

Editing text needs the right to change pages in the workspace, and a key you may use there.

## Reading a page in another language

You can read any page you have access to in another language. The page does not change, and nobody else sees your choice.

1. In the **Page actions** menu, choose **Translate the page…**.
2. Choose the **Language**, then click **Translate**.

![A page shown in another language, under the banner of the translation](images/ai-translation.png)

The translation takes the place of the page. Links, images, files, tables, databases and formatting stay where they are; code, formulas, addresses and names of linked pages are not translated. **Show the original** goes back to the page, where you can edit.

- Translations are kept: opening the same one again, for you or for another reader, sends nothing to a model. Languages already translated are marked in the list, and readers without a key can open them.
- As soon as the title or the content of the page changes, its translations are no longer used. If one is on your screen, Trameo says that the page has changed, and offers **Translate again**.
- A translation is shown only when it is whole: if the model fails or you stop it, nothing is kept.

Translating needs the network and a key you may use here, and follows the choices made for [folders and pages kept away from AI](#keeping-folders-and-pages-away-from-ai).

## Refining a proposal

A page or a text proposed by the assistant can be corrected before you accept it, for example “the structure is good, but add a day at the beach”.

1. Under the proposal, write the change in **Ask for a change…**.
2. Click **Ask for this change** (or press <kbd>Ctrl</kbd> + <kbd>Enter</kbd>).

The new version is written in place of the one shown, from the latest version: the assistant keeps what you did not ask to change. Nothing is put into the page meanwhile. You can ask for as many changes as you like.

![A second version of a proposal, with the field to ask for another change](images/ai-refine.png)

- The arrows next to the counter (for example 2/3) show the earlier versions again.
- **Accept** keeps the version shown.
- If a change fails or you stop it, the earlier versions are still there.

For an edited passage, the passage stays struck through, and if it changes meanwhile, the proposal can no longer be accepted nor refined.

Each change counts as a new request to the assistant, in the usage and the quotas.

## Generating an image

The assistant can draw an image from a description and put it in the page.

1. Place the caret where the image should go, type `/ai-image` and choose **Generate an image with the assistant**.
2. Describe the image, choose its shape (**Square**, **Landscape** or **Portrait**), then click **Generate** (or press <kbd>Ctrl</kbd> + <kbd>Enter</kbd>).

The image appears where the caret was, as a proposal. Only you see it.

![An image proposed by the assistant, waiting to be accepted](images/ai-image.png)

- **Accept** puts the image into the page, as an ordinary image block: you can resize it, align it or delete it like any other.
- **Reject** drops it.

Only keys whose provider offers a model that generates images can be used: OpenAI, Google Gemini, or a self-hosted image model. The image models of a key are offered in the menu next to **Generate**; the choice is remembered on this device.

Generating an image needs the right to change pages in the workspace, and such a key. The image is a file of yours: it counts in your storage quota, when your server sets one.

The assistant also draws page covers, for pages, databases and rows: see [Title, icon and cover](pages.md#title-icon-and-cover).

## Tools of other services

When the administrator has declared MCP servers (a calendar, an issue tracker, home automation…) and an owner of the workspace has chosen them, the assistant can use their tools while answering: look up the next events, create a ticket… Each tool used shows above the answer, with its result: **ran**, **failed to run** or **not run**.

A tool that only reads, with nothing but numbers within a short range, dates or set choices as values, runs at once. Any other first shows what it is about to do, with its values: click **Run** to let it, or **Don't run**; the assistant then goes on with its answer.

![A tool waiting for confirmation](images/ai-mcp-confirm.png)

An owner chooses the servers in **Members and settings** › **AI assistant**, under **Tools of MCP servers**.

## Keys

The assistant needs a key. There are three kinds:

- **Personal keys**: only you can use them, in every workspace you can read.
- **Workspace keys**: added by an owner of the workspace, used by the members whose role they choose. Every owner of the workspace sees them and can delete them; only the owner who added a key can change it. A key stops being used as soon as the person who added it is no longer an owner of the workspace.
- **Instance keys**: added by the administrator, usable in every workspace by the roles they choose.

When no key can be used, the panel says so: add your own key, or ask the owner of the workspace or the administrator.

### Adding a key

Personal keys are in **My account** › **AI assistant**, workspace keys in **Members and settings** › **AI assistant** (owners only).

![Adding a key](images/ai-keys.png)

1. Click **Add a key**.
2. Choose the **Provider**. For a self-hosted model, choose **Self-hosted model** and give the **URL of the server**, an OpenAI-compatible address that must be reachable from the Trameo server; the **API key** is then optional.
3. Paste the **API key**, give the key a **Name**, and for a workspace key tick **Who may use it**.
4. Click **Add the key**. Trameo checks the key with the provider and lists its models.

A key is never shown again once added: only its last four characters are. Each key then offers:

- **Default model**: the model used when you leave the choice on **Automatic**.
- **Who may use it** (workspace and instance keys): the roles allowed to use it.
- **Quota per person** (workspace and instance keys): what each person may use with it **per day**, **per week** or **per month**, in tokens, in money, or both; the first one reached blocks. Both empty: no limit. Requests to a model without a price count in tokens only; with a quota in money only, such models are not offered.
- **List the models again**, when the provider offers new models.
- **Replace the key**, for example when the provider gave you a new one.
- **Usage**: the requests, tokens, images and their cost over the last 30 days, per person for a workspace or instance key. Requests to a model without a price have an unknown cost. For the key of semantic search, **Indexing (semantic search)** counts the pages sent to be indexed.
- **Delete the key**.

The usage of all the keys you used, whoever added them, is shown in **My account** › **AI assistant**.

### Quotas

When a key has a quota, what is left for you appears next to it in the menu of keys and models, for example "12,000 tokens left today" or "CHF 1.20 left this month". The counter starts again at the beginning of each day, week (from Monday) or month.

![The quota of a key, in tokens and in money per person and per month](images/ai-quota.png)

- When your quota on a key is used up, the assistant uses the next key you may use.
- If you chose that key yourself, the request is refused until the quota starts again; the menu says when.
- A request started before the quota is used up is completed, even if it goes beyond it.
- When little is left on a key, requests you send at the same time (from several tabs or devices) are not all accepted: wait for the first answer, then ask again.

### AI guidelines

An owner of the workspace can choose a page of the workspace as its **AI guidelines**, in **Members and settings** › **AI assistant**. Write it like any page, for AI: how the workspace is organised, where each kind of page goes, the format of pages, the templates and properties to use. The assistant follows it when it writes or suggests content, and so do the [AI tools connected through MCP](api.md#ai-tools-mcp). Choose **No guidelines** to stop using it. Only an owner chooses which page is the guidelines, but anyone who can edit the workspace's pages can change that page's content.

For example:

```markdown
## Structure

- Meeting notes go under **Meetings**, one page per meeting, titled `YYYY-MM-DD Subject`.
- Projects each have a page under **Projects**; their tasks go in the **Tasks** database.

## Format

- Start a meeting note from the **Meeting** template; fill **Date** and **Participants**.
- Write decisions under the heading **Decisions**, actions as tasks (`- [ ]`).
- Tag pages with the name of their project.
```

![The AI guidelines page of a workspace](images/ai-guidelines.png)

### Turning the assistant off in a workspace

An owner of the workspace can tick **Turn AI off in this workspace, whatever the key (personal ones too)** in **Members and settings** › **AI assistant**. Nobody can then use the assistant in this workspace.

### Keeping folders and pages away from AI

Anyone who may edit a folder, a page or a database can choose which models may read it: open its **Folder actions**, **Page actions** or **Database actions** menu, then the AI submenu:

- **All models**: the default.
- **Local models only**: only a self-hosted model whose server is on the same machine as Trameo or on your local network may read it. The assistant only offers such keys there. A conversation in which a local model has answered can then only be continued with a local model. In the same way, once a local model has run in an automation, the steps that follow, and the automations that its changes trigger, can only use local models. A proposal written by a local model can also only be refined with a local model.
- **Off**: no model reads it, and the assistant cannot be used in it.

![Choosing which models may read a folder](images/ai-access.png)

The choice applies to everything inside: its subpages, the rows of a database, the passages of semantic search. A subpage can be restricted further, never less: the choices its parents forbid are greyed out, with **Restricted by a parent folder**. A page moved or copied to another workspace keeps the access it had; a page merged with a more restricted one takes the restriction of that page.

Pages AI may not read are left out of what is sent from other pages too (subpages, passages, templates, AI guidelines, lists of pages and open tasks, synced blocks), and out of what an [automation](automations.md) gives to AI.

## For the administrator

The settings of the instance are in **Administration** › **AI assistant**:

- **AI is on for this instance**: untick it to turn the assistant off everywhere.
- **Order of the keys**: which kind of key is used first when several can be. Everyone who added a key is notified when the order changes.
- **Workspace owners may give a URL** and **Each person may give a URL for their own key**: whether self-hosted models and other custom addresses are allowed for workspace keys and for personal keys.
- **Private addresses they may reach**: the addresses of your network that these custom URLs may use, one per line; other private addresses are refused.
- **Preferred model of the assistant**: the model used when a key gives access to it.
- **Preferred model for writing pages**: the same for writing pages; empty, the preferred model of the assistant is used.
- **Preferred model for editing text**: the same for editing text and translating pages; empty, the preferred model of the assistant is used.
- **Preferred model for images**: the model used for images when a key has it; empty, the first image model of the key.
- The allowed models of each provider, separated by commas: leave empty to allow all of them.
- **Semantic search**: choose an **Embedding model** among those of the instance keys to find pages by meaning in search and let the assistant answer from the whole workspace. The text of every page of the workspaces where AI is on is then sent to the provider of that key to be indexed, and kept up to date; the line below says how many pages are indexed and how many are waiting. Changing the model indexes every page again; **None: no semantic search** removes the index. **Semantic search is on** pauses it without removing the index. For a key added before, use **List the models again** for its embedding models to appear.
- **Prices**: the **Currency** of costs and of quotas in money, and the price of each model, per million tokens of **Input** and **Output**, or per **Image**. Trameo comes with a list of the providers' public prices, in US dollars, dated: check it, change it with **Save the prices**, complete it with **Add a price**. A price applies to the versions of its model too (`gpt-x` covers `gpt-x-2026-01-01`). With another currency, only the prices you enter apply. **Restore the prices shipped with Trameo** goes back to the list. The cost of each request is counted when it is made: a later change of price does not change it.
- **Keep the assistant conversations (months)**: 0 keeps them forever.
- **Instance keys**: the keys you offer to the whole instance.
- **MCP servers**: click **Add an MCP server**, give a **Name**, the **Address** of its MCP endpoint and, if it asks for one, a **Header** and its **Value** (for example `Authorization` and `Bearer` followed by a token). Trameo connects to it and lists its tools, each marked **Reads only** or **Asks for confirmation**. The value of the header is never shown again.

![The MCP servers of the instance](images/ai-mcp-servers.png)

![The prices of the models](images/ai-prices.png)

## Limitations

- The assistant needs the network, and the provider or the self-hosted model must be reachable from the Trameo server.
- Without semantic search, the assistant only reads the page you are on and its subpages, not the rest of the workspace. It never reads attached files and images.
- Semantic search only finds the passages closest to the question: an answer that needs many pages at once may miss some.
- Semantic search needs a provider that offers embedding models (OpenAI, Mistral, Google Gemini, Voyage AI or a self-hosted model): Anthropic and DeepSeek do not.
- Voyage AI only serves semantic search: it can only be added as an instance key, and is never offered for questions, writing or images.
- The very end of a very long page is not used by semantic search.
- With a provider account whose limits are low (a free account, for example), the first indexing can take a while.
- The assistant edits text, lists and tables only: a passage holding files, images, databases, synced blocks or mentions is refused.
- The content of the databases shown in a page is not translated. A page that shows content AI may not read (a synced block, a row template) cannot be translated.
- A translation made with a personal key at a custom address is shown to its owner only, not to other readers.
- Text colours and highlights of an edited passage are not kept.
- Image models are recognised by their name: a self-hosted model whose name does not say it draws images is not offered for images.
- Anthropic, Mistral and DeepSeek do not generate images.
- An answer from a provider larger than 32 MiB (60 MiB for an image) is refused.
- A request to a model without a price counts in tokens only. An image without a price counts only the tokens its provider reports.
- Quota periods follow UTC time.
- Personal keys have no quota.
- A proposal is lost if you leave the page before accepting it, with all its versions.
- An image proposal cannot be refined: ask for a new image with another description.
- A key cannot be shown again once added: replace it if you lost it.
- The assistant is unavailable until the administrator of the server has set it up.
- Tools of MCP servers are used in questions to the assistant only, not to write or edit pages nor in automations.
- An MCP server that cannot be reached is left out of the answer; the assistant says so above it.
- A tool waiting for confirmation is forgotten after 15 minutes.
- Only MCP servers reached over HTTP (Streamable HTTP) can be declared.
