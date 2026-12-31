# Administration

This section is for the administrator of the Trameo server. To install or update the server itself, see [Installing and updating a server](installation.md). Click your name at the bottom of the sidebar, then **Administration**.

The tabs on the left are grouped into sections:

- **Instance**: **Backups**, **Modules**, **AI assistant**, **PDF export**;
- **People**: **Invitations**, **Accounts**, **API tokens**;
- **Workspaces**: **Deleted workspaces**.

Click a tab to show its settings on the right. With the keyboard, the up and down arrows move from one tab to the next. On a narrow screen, such as a phone, choose the tab in the list at the top of the window.

## Inviting someone

New accounts are created from invitation links. In the **Invitations** tab, under **Invite someone**:

1. **Email address** (optional): the person who may use the link. Without an address, anyone can use it.
2. **Join the workspace**: a shared workspace the new account joins, or **None (personal workspace only)**.
3. **Role**: the role in that workspace ([Workspaces and sharing](workspaces-and-sharing.md#members-and-roles)).
4. Click **Create an invitation link**, then **Copy**, and send the link to the person. If the copy fails, the link is selected: press Ctrl+C (⌘C) to copy it.

The link works once and expires after 7 days; it is shown only once. **Pending invitations** lists the links not used yet, with their expiry date; **Cancel the invitation** makes a link unusable.

## Accounts

The **Accounts** tab lists every account of the server, with its name and address. Administrators are marked **Administrator**, disabled accounts **Disabled**, and your own account **you**. Under each address, **Files** gives the space taken by the files the account added, in every workspace, and the storage quota of each account when the server sets one.

![The accounts of the server, while deleting one of them](images/admin-accounts.png)

Click the “⋯” button (**Actions**) next to an account to act on it:

- **Make administrator** gives the account access to **Administration**; **Remove administrator** takes it away. The server always keeps at least one administrator.
- **Disable the account** signs the person out on all their devices, revokes their API tokens and stops them from signing in; their automations are suspended the next time they would run, and their content stays in place. **Re-enable the account** lets them sign in again with their usual password.
- **Reset the password** signs the person out on all their devices, revokes their API tokens and shows a temporary password, once. Click **Copy** and give it to the person: they sign in with it within 7 days, and must choose a new password right after.
- **Delete the account** first shows what happens to the workspaces of the person, then deletes the account for good once you confirm. No content is lost:
  - their personal workspace becomes a shared workspace, and you become its owner;
  - you become the owner of the shared workspaces of which they were the only owner;
  - they leave the other shared workspaces.

You cannot disable, reset the password of or delete your own account from here. To delete your own account, see [Deleting your account](getting-started.md#deleting-your-account).

## API tokens

The **API tokens** tab lists every access token of the server, with its owner's name and address, its access, its workspaces, its expiry and when it was last used (see [API tokens](getting-started.md#api-tokens)). Click **Revoke** to stop a token at once: the person keeps their account and their other tokens.

Disabling an account revokes its tokens: once re-enabled, the person creates new ones. A deleted account's tokens are deleted with it.

## Connected applications

AI assistants that add Trameo as a connector (Claude, ChatGPT…) connect through OAuth ([steps and hosts for each assistant](connect-ai-tools.md)). In **Connected applications**, choose which **Applications allowed to connect**:

- **Off: no application can connect** (the default);
- **Any application**;
- **Applications that redirect to the hosts below**: list them, one per line, for example `claude.ai`, `chatgpt.com`, or `localhost` for applications on the person's own computer; an application that opens its own address scheme (`com.example.app:/…`) is listed by that scheme followed by a colon (`com.example.app:`); `*.example.org` allows its subdomains;
- **Each application, once approved by an administrator**: a new application shows **Waiting for approval** until you click **Approve**.

Choosing this last setting does not put back on hold the applications registered under another one: they stay approved. Review the list of **Registered applications** after choosing it, and delete those you do not want.

The server needs to know its public address for this. In its `.env` file, set `TRAMEO_PUBLIC_URL` to the address at which people open Trameo, for example `https://notes.example.org`, then run `docker compose up -d`. Until then, no application can connect, and a warning says so in this tab.

The list of **Registered applications** shows each one with the addresses it redirects to and its number of connections. Deleting an application disconnects it from every account. Choosing **Off: no application can connect** again stops new connections at once, and connected applications within the hour.

## Deleted workspaces

The **Deleted workspaces** tab lists the shared workspaces their owners deleted, and the personal workspaces of the people who deleted their own account, with who deleted them, when, and the date they will be erased for good, 30 days after their deletion.

![A deleted workspace, in the administration](images/admin-deleted-workspaces.png)

**Restore** gives a workspace back to its members, with its pages, their roles unchanged. If none of its owners has an account any more, you become its owner.

## Backups

The **Backups** tab shows the state of the backups of the server:

- when backups run, and how many are kept;
- the alerts set up if a backup fails or is too old;
- each backup with its date, size and status: **Proven** (restored successfully in a test), **Failed**, **Running** or **Not proven**.

**Back up now** starts a backup at once. The settings, the copies on another machine, encryption and restoring are explained in [Backing up and restoring](backup.md).

When the last backup failed or is late, a warning (**Backup failing** or **Backup late**) appears above your name in the sidebar; click it to open **Administration**.

## Modules

Extension modules add blocks to the editor and steps to automations. The **Modules** tab installs, updates and removes them for the whole instance. Only administrators of the instance see this tab.

### Security

A module runs with the full rights of Trameo. Its code runs on the server and in the browser of every member. It can read every workspace, the stored secrets and the database, reach the network, and stop Trameo from working. Install only modules from people you trust.

Before a module is installed or updated, Trameo shows:

- its name, version, author, license and source address;
- the SHA-256 checksum of its package;
- whether the package is signed: **Signed by a trusted key**, **Signed by a key that is not trusted here**, or **Not signed**, with a stronger warning for the last two;
- the permissions it declares (network, files, notifications, pages, workspaces, secrets), shown for information: they are not enforced. An update marks the permissions it adds as **(new)**;
- the parts of Trameo it uses outside the module API, if any.

You confirm by typing the module's id.

### Install or update a module

1. Click **Install from a package…** and choose the module's `.zip` file, or paste the package's `https://` address and click **Check the package**.
2. Read what Trameo shows, type the module's id, then click **Install the module** (or **Update the module**).

![Checking a module before installing it](images/admin-modules.png)

Trameo restarts in a few seconds to load the module. Its blocks then appear in the “/” menu on every device, online and offline. An update brings the blocks already in the pages to the module's new version.

### Manage the installed modules

Each installed module shows its version, its signature and its status: **In service**, **Disabled**, or why it is not loaded, for example **Not loaded: its package changed since it was installed**.

- **Enabled** turns the module on or off.
- **Where it can be used**: **Every workspace**, or only the workspaces you tick. Untick the last one, and nothing changes until you tick another one or click **Allow every workspace**. Elsewhere, its blocks stay visible but cannot be inserted.
- **Remove** asks you to type the module's id. Its blocks stay in the pages, shown as unsupported, and the automations that use it are suspended.

Turning a module off or removing it also suspends the automations that use it. Limiting it to some workspaces suspends those of the other workspaces.

The **Audit log** lists every installation, update, change and removal, with who made it, when, and the package's checksum.

### Reloading after a change

When the modules of the server change (a module installed, updated, turned on or off, removed, or its workspaces changed), a bar at the top of the page says **The modules of this server have changed.** on every device, in the browser and in the Windows and Android applications. **Reload** reloads the application with the new modules; until then, it keeps the modules it loaded. The bar can also be closed without reloading.

![The bar shown when the modules of the server have changed](images/modules-changed.png)

### Safe mode

If a module stops Trameo from starting, the server can start in safe mode, without any extension module. A notice then shows at the top of the **Modules** tab: remove or turn off the module, then restart without safe mode.

## AI assistant

The **AI assistant** tab turns the assistant on or off for the whole instance and sets its keys, the models allowed, semantic search, the MCP servers whose tools it may use, and how long conversations are kept: see [AI assistant](ai-assistant.md#for-the-administrator).

## PDF export

The **PDF export** tab chooses what **Export as PDF**, in the menu of a page, does:

- **Print with the browser** (default) opens the print window, where each person chooses “Save as PDF”;
- **Made by the server** downloads the PDF at once, laid out the same way for everyone.

![The PDF export tab, in the administration](images/admin-pdf.png)

**Made by the server** can be chosen only while the rendering service of the server runs; it is [started on the server](installation.md#optional-services). If it stops answering, pages print with the browser until it is back.

## Limitations

- A PDF made by the server shows the page as it is saved on the server: changes still being sent from a device are not in it.
- The permissions declared by a module are not enforced.
- Installing, updating, turning off or removing a module restarts Trameo: connected members are reconnected after a few seconds.
- The packages of the installed modules are not in the backups: after restoring a backup on a new server, install the modules again.
- Safe mode, trusted signing keys and the largest package size are set on the server, not in the app.
- A deleted workspace cannot be restored once it is erased, nor erased before its date.
- Restoring a backup, encrypting the backups and setting up alerts are done on the server, not in the app.
- A temporary password cannot be shown again once you click **Done**: reset the password again.
- An invitation link cannot be shown again once its window is closed: cancel it and create a new one.
