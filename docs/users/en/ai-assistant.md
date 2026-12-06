# AI assistant

Ask an AI model about the page you are reading and its subpages: summarize them, find a piece of information, prepare what comes next. The assistant works with an API key from a provider (Anthropic, OpenAI, Google Gemini, Mistral, DeepSeek) or with a self-hosted model.

![The assistant answering a question about a page](images/assistant.png)

## Asking the assistant

On a page, click **Assistant** at the top right. The panel opens on the right of the page; it replaces the **Comments** panel if it was open.

Write your question, then click **Send** or press <kbd>Enter</kbd> (<kbd>Shift</kbd> + <kbd>Enter</kbd> starts a new line). The answer appears as it is written; **Stop** interrupts it. The assistant answers in the language of the interface, unless you ask it otherwise in your question.

When several keys can be used, **Key and model** chooses which one and which model answer; **Automatic** follows the order set by the administrator. Your choice is kept on this device.

## What is sent

Nothing leaves Trameo until you send a question. Above the question field, a line says what will be sent with it, for example **Sends: “Trip to Lisbon” and 2 subpages**: the question, the page you are on and its subpages, and the previous messages of the conversation. A long page or a page with many subpages may be cut to fit what the model can read.

To check each request before it leaves, tick **Confirm each request to the assistant, with the pages it sends** in **My account** › **AI assistant**. Each question then shows the provider, the model and the list of the pages, and waits for you to confirm.

## Conversations

Each question and its answer are kept in a conversation that only you can read, not even the owner of the workspace or the administrator. The menu at the top of the panel lists your conversations in this workspace and opens an earlier one; **New conversation** starts a fresh one, and **Delete this conversation** erases it.

Conversations are erased after a time set by the administrator (12 months unless they changed it).

## Keys

The assistant needs a key. There are three kinds:

- **Personal keys**: only you can use them, in every workspace you can read.
- **Workspace keys**: added by an owner of the workspace, used by the members whose role they choose. Only the owner who added a key sees it.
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
- **List the models again**, when the provider offers new models.
- **Replace the key**, for example when the provider gave you a new one.
- **Usage**: the requests and tokens of the last 30 days, per person for a workspace or instance key.
- **Delete the key**.

The usage of all the keys you used, whoever added them, is shown in **My account** › **AI assistant**.

### Turning the assistant off in a workspace

An owner of the workspace can tick **Turn AI off in this workspace, whatever the key (personal ones too)** in **Members and settings** › **AI assistant**. Nobody can then use the assistant in this workspace.

## For the administrator

The settings of the instance are in **Administration** › **AI assistant**:

- **AI is on for this instance**: untick it to turn the assistant off everywhere.
- **Order of the keys**: which kind of key is used first when several can be. Everyone who added a key is notified when the order changes.
- **Workspace owners may give a URL** and **Each person may give a URL for their own key**: whether self-hosted models and other custom addresses are allowed for workspace keys and for personal keys.
- **Private addresses they may reach**: the addresses of your network that these custom URLs may use, one per line; other private addresses are refused.
- **Preferred model of the assistant**: the model used when a key gives access to it.
- The allowed models of each provider, separated by commas: leave empty to allow all of them.
- **Keep the assistant conversations (months)**: 0 keeps them forever.
- **Instance keys**: the keys you offer to the whole instance.

## Limitations

- The assistant needs the network, and the provider or the self-hosted model must be reachable from the Trameo server.
- The assistant only reads the page you are on and its subpages, not the rest of the workspace, nor the attached files and images.
- The assistant answers questions; it does not change pages.
- A key cannot be shown again once added: replace it if you lost it.
- The assistant is unavailable until the administrator of the server has set it up.
