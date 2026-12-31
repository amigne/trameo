# Getting started

## Signing in

Open the address of your Trameo server in a browser. On the **Sign-in** screen, type your **Email address** and your **Password**, then click **Sign in**.

If you forgot your password, ask the administrator of your Trameo server: they can reset it. If the sign-in screen says your account is disabled, ask them too.

### Signing in with a temporary password

When the administrator resets your password, they give you a temporary password. Sign in with it within 7 days: the screen **Choose a new password** appears at once. Type the **Temporary password** again, your **New password** and the same password once more in **Confirm password**, then click **Change password** to open Trameo. Until then, nothing else can be done with this account.

![Choosing a new password after signing in with a temporary one: the confirmation differs](images/password-change.png)

Past 7 days, the temporary password no longer signs in: ask the administrator for a new one.

### Creating your account from an invitation

To join Trameo, you need an invitation link, sent by the administrator or by a member of a shared workspace. Open the link: the **Join Trameo** screen says who invites you, and to which workspace if any. Fill in **Your name**, **Email address**, **Password** and **Confirm password**, then click **Create my account**.

An invitation link works once and for a limited time. If it has already been used or has expired, the screen says so: ask for a new one.

### The very first account

On a new server with no account yet, the screen **Create the administrator account** appears instead. It asks for the **Setup code** given by whoever installed the server, then your name, address and password, typed twice. This account administers the server.

### Typing a new password twice

Each time you choose a new password, type it twice: in the password field, then in **Confirm password**. While the two differ, the message _The two passwords are different._ appears under **Confirm password** and the form cannot be sent.

## A tour of the interface

The window has two parts: the sidebar on the left, and the open page on the right.

![The sidebar on the left and an open page on the right](images/interface.png)

### The sidebar

From top to bottom:

- The name of the workspace. Click it to switch to another workspace, open its settings, import or export notes, or create a shared workspace.
- **Search** (<kbd>Ctrl</kbd> + <kbd>K</kbd>, <kbd>⌘</kbd> + <kbd>K</kbd> on a Mac) finds pages by their title, content, properties and tags.
- **Home** opens the home page an owner chose for the workspace ([Workspaces and sharing](workspaces-and-sharing.md)), otherwise its first page, or offers to create one if there is none.
- **Today's journal** opens the page of the day in your personal workspace, and creates it if needed.
- **Pages**: the tree of your pages, folders and databases, followed by **New page**, **New folder** and **New database**.
- **Collections** and **Tags**: lists of pages gathered by rules or by tag.
- **Properties**: the properties used in the workspace.
- **Templates**: the pages from which new pages can start.
- **Trash**: deleted items, which can be restored. The number of items is shown next to it.
- The theme button (**Theme: system**, **Theme: light** or **Theme: dark**): each click switches to the next one. The system theme follows the setting of your device.
- Your name: your account, and **Sign out**.

To hide the sidebar, click **Collapse the sidebar** at its top, or press <kbd>Ctrl</kbd> + <kbd>\\</kbd> (<kbd>⌘</kbd> + <kbd>\\</kbd> on a Mac). Bring it back with **Expand the sidebar** or the same keys.

To change the width of the sidebar, drag its right edge; double-click the edge to go back to the default width. With the keyboard, focus the edge (**Width of the sidebar**) and press <kbd>←</kbd> or <kbd>→</kbd>. The width is kept in your account, on all your devices.

On a phone, the sidebar is hidden: tap **Expand the sidebar** at the top left of the page to open it over the page. It closes when you open a page, or when you tap beside it.

### The top of a page

- The breadcrumb shows where the page is; each part opens the page or folder it names.
- The synchronization status:
  - **Synced**: everything is saved on the server;
  - **Syncing…**: changes are being sent;
  - **Connecting…**: the connection to the server is being set up;
  - **Offline**: the server cannot be reached. Your changes are kept on your device and sent when the network is back.
- **Page actions** (the “⋯” button): everything you can do with the page.

## Tabs

Tabs keep several pages, folders and databases open, from any of your workspaces, and let you switch between them. The tab bar is above the page.

- **New tab**: the “+” button at the end of the tab bar, or <kbd>Alt</kbd> + <kbd>T</kbd>. The new tab opens on the workspace home; then open a page the usual way.
- **Open in a new tab**: in **Page actions**, or in the menu of a page in the tree. A click with the middle button on a page of the tree, on a page link or on a search result does the same, as does <kbd>Ctrl</kbd> + click on a page link and <kbd>Ctrl</kbd> + <kbd>Enter</kbd> in the search.
- Opening a page from the sidebar, the search or a link shows it in the current tab.
- To switch tabs, click a tab, or press <kbd>Ctrl</kbd> + <kbd>Alt</kbd> + <kbd>→</kbd> or <kbd>←</kbd> for the next or previous one, and <kbd>Alt</kbd> + <kbd>1</kbd> to <kbd>8</kbd> for a given tab (<kbd>Alt</kbd> + <kbd>9</kbd>: the last one).
- To close a tab: its cross of the tab, a click with the middle button on the tab, or <kbd>Alt</kbd> + <kbd>W</kbd>.
- When the tabs do not all fit in the bar, an arrow appears at each end that hides some: click it to go further, or hold it to keep scrolling. The mouse wheel over the bar and the touchpad scroll it too. The current tab is always brought into view.
- To reorder the tabs, drag a tab to its new place; held near an end of the bar, it scrolls the bar.
- A tab can show a page of another workspace: its name is shown next to the title, and switching to that tab also switches the sidebar to its workspace.
- Each tab has its own history: the arrows at the start of the tab bar go back and forward within the tab. A tab you come back to shows its page where you left it.
- Your tabs are kept on this device: they are back after reloading Trameo or signing in again. With Trameo open in several windows of the browser, each window has its own tabs, and the tabs that come back are those of the last window you used. Signing out closes them.

On a narrow screen, the number of open tabs is shown at the top of the page: tap it to see the list of tabs, switch to one, close one or open a new tab.

![The tab bar above a page, with several tabs open](images/tabs.png)

![The tab bar with more tabs than it can show, and an arrow at each end](images/tabs-arrows.png)

Limitations:

- Up to 20 tabs can be open at once.

## Your account

Click your name at the bottom of the sidebar, then **My account**. The tabs on the left are grouped into **Account** (**Profile**, **Password**, **Devices**, **API tokens**, **Delete my account**) and **Preferences** (**Display**, **Notifications**, **AI assistant**). On a narrow screen, choose the tab in the list at the top of the window.

### Profile and password

- **Display name** (**Profile** tab): the name others see (in mentions, in the members of a workspace). Click **Save** after changing it.
- **Password** (**Password** tab): type your **Current password**, a **New password** of at least 8 characters and the same password once more in **Confirm password**, then click **Change password**. Your other devices are signed out and your API tokens revoked, those of the Windows and Android apps included.

### Devices

The **Devices** tab lists the devices where you are signed in: the browser and system of each one, when it signed in and when it was last used. **This device** marks the one you are using.

- Click **Sign out device** next to a device you no longer use: it is signed out at once, open pages included, and must sign in again.
- **Sign out all other devices** signs out every device but this one.

To sign out this device, use **Sign out** in the menu under your name.

A device that is not used for 30 days is signed out on its own, and every device signs in again 90 days after signing in, even when it is used every day.

![The devices where the account is signed in](images/account-devices.png)

### API tokens

A token lets a script or another application use Trameo in your name, without your password. It never has more rights than you: if you leave a workspace, your tokens lose it too.

In the **API tokens** tab, click **New token**, then choose:

- a **Name**, to remember what the token is for;
- the **Access**: **Read only**, or **Read and write**;
- when it **Expires after**: 7, 30 or 90 days, 1 year, or **No expiry**;
- the **Workspaces** it reaches: **All my workspaces, including future ones**, or **Only these workspaces:** those you tick. A token limited to some workspaces cannot change your notification settings, mark your notifications as read or manage your own AI keys.

Click **Create token**. The token is shown once: click **Copy**, keep it somewhere safe, then click **Done**.

The list shows each token with the end of its value (`trm_…abcd`), its access, its workspaces, its expiry and when it was last used. Click **Revoke** to stop a token at once.

A token cannot manage tokens, change the password, sign out devices, delete the account or administer the instance (accounts, settings, instance keys of the AI assistant): sign in for that.

![The API tokens of the account](images/account-tokens.png)

### Language, region and formats

In the **Display** tab:

| Setting                                                    | What it changes                                                                                |
| ---------------------------------------------------------- | ---------------------------------------------------------------------------------------------- |
| **Language and region**                                    | The language of the interface, and the default formats of dates, times and numbers.            |
| **Time zone**                                              | The time zone in which times are shown. By default, the one of the server.                     |
| **Date format**                                            | How dates look in pages. Only you see dates this way: everyone reads them in their own format. |
| **Near dates in words (“today”, “tomorrow”, “in 3 days”)** | Shows close dates in words instead of numbers.                                                 |
| **Time**                                                   | 24-hour or 12-hour clock, or the one of the region.                                            |
| **Numbers**                                                | The decimal and thousands separators, or those of the region.                                  |

Changes apply at once, to open pages too.

Under these settings, **Width of new pages** has one choice for the **Journal**, one for the **Scratchpad** and one for the **Reading list**: **Same as the personal workspace** (by default), **Narrow**, **Wide** or **Full width**. It is given to the pages created from then on, on all your devices ([Page width](pages.md#page-width)).

![The width of the new pages of the journal, the scratchpad and the reading list](images/account-page-width.png)

Date fields (date properties, due dates, review dates…) follow these settings too. They show the date in your **Date format**; a long date is shown in the medium format. They read a date typed in the order of your region (`26/12/2026` or `12/26/2026`), with the name of the month (`26 Dec 2026`), or as `2026-12-26`; without a year, the next such day is taken. A typed date is kept when you press <kbd>Enter</kbd> or leave the field.

The calendar button next to a field opens a calendar in your language, with weeks starting on the first day of your region. The arrow keys move from day to day, <kbd>Page Up</kbd> and <kbd>Page Down</kbd> from month to month (with <kbd>Shift</kbd>, from year to year), <kbd>Enter</kbd> picks the day and <kbd>Escape</kbd> closes the calendar. Days that cannot be chosen are greyed out.

![A date field with its calendar](images/date-calendar.png)

### Deleting your account

In the **Delete my account** tab, click **Delete my account…**. Trameo first shows what will happen:

- your personal workspace is deleted with its pages. An administrator can still restore it for 30 days, then it is erased for good;
- you leave the shared workspaces you are a member of.

To keep a copy of your pages, click **Export my personal workspace** before going further (see [Exporting a whole workspace](export.md#exporting-a-whole-workspace)).

Type your **Password**, then click **Delete my account**. You are signed out on all your devices, and the copies kept on this device are erased.

![Deleting your own account](images/delete-account.png)

Your account cannot be deleted while:

- you are the only owner of a shared workspace: make another member its owner (see [Members and roles](workspaces-and-sharing.md#members-and-roles)) or delete it (see [Deleting a shared workspace](workspaces-and-sharing.md#deleting-a-shared-workspace)) first;
- you are the only administrator of the server: make another account an administrator first (see [Accounts](administration.md#accounts)).

## When something cannot be shown

When a block, a row of a list, a card, a comment or a notification cannot be shown, a short notice takes its place, and the rest of the page and of the window keeps working. For a block, **Retry** shows it again; so does any change to it.

When a whole page or the sidebar cannot be shown, its notice gives the error and **Try again**. Opening another page tries again too. When the whole window cannot be shown, **Reload** reloads it. If it happens again, give the error with the version of Trameo (see [About Trameo](#about-trameo)) when you report the problem.

## About Trameo

To see which version of Trameo you are using, click your name at the bottom of the sidebar, then **About Trameo**. The window shows the **Version** and, depending on how the server was installed, the **Build date** or the **Commit** it was built from.

In the Windows and Android apps, the window has two parts: **Application**, the version and build date of the app on your device, and **Server**, the version of the server it is connected to. Give both when you report a problem, since they may differ.

## Signing out

Click your name at the bottom of the sidebar, then **Sign out**.

You are also signed out on a device after 30 days without using Trameo there, and in any case 90 days after you signed in on it: sign in again to go on.
