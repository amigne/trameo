# Workspaces and sharing

A workspace has its own pages, tags, properties, templates and members. Every account has a personal workspace, which only its owner sees. To work with others, create a shared workspace.

## Switching workspace

Click the name of the workspace at the top of the sidebar: the list shows every workspace you belong to, with your role in each (**Personal** for your own). Click one to open it.

![The menu of the workspace](images/workspace-menu.png)

## Creating a shared workspace

In the same menu, choose **New shared workspace**, type the **Workspace name**, then click **Create the workspace**. You are its owner.

![Creating a shared workspace](images/new-workspace.png)

## Members and roles

In the menu of the workspace, choose **Members and settings** (**About this workspace** for your personal workspace). Its tabs are **General** (name of the workspace, home page, default page width, deletion) and **AI assistant** for owners, **Automations** for owners and editors allowed to manage them, and **Members** for everyone in a shared workspace.

| Role          | What the member can do                 |
| ------------- | -------------------------------------- |
| **Owner**     | changes everything and manages members |
| **Editor**    | creates and changes pages              |
| **Commenter** | reads and comments on pages            |
| **Reader**    | reads pages                            |

Commenting is described in [Comments](comments.md).

An owner can:

- rename the workspace (**General** tab: **Workspace name**, then **Rename**);
- choose the **Home page** of the workspace (**General** tab): the page, folder or database that **Home** opens for every member. With **None: the first page**, **Home** opens the first page of the tree;
- choose the **Default page width** of the workspace (**General** tab): **Narrow**, **Wide** or **Full width**. The pages created from then on take it, whoever creates them and however ([Page width](pages.md#page-width)). Databases keep their own default;
- add a member who already has an account (**Members** tab): type their address in **Add an existing account**, choose their role, then click **Add**;
- change the role of a member;
- allow an editor to **Manage automations**: they create and manage their own automations of the workspace ([Automations](automations.md)). Without it, or with another role, their automations are suspended;
- remove a member (**Remove from the workspace**).

Any member can **Leave the workspace**.

To invite someone who has no account yet, ask the administrator of the server for an invitation link to this workspace ([Administration](administration.md#inviting-someone)).

![Adding a member](images/workspace-members.png)

![Choosing the home page of the workspace](images/workspace-home.png)

## Working together on a page

Several members can write in the same page at the same time: each one's changes show for the others as they type.

The avatars of the other members who have the page open show at the top of the page, next to its buttons; hover over them to read their names. In the text, each member's cursor and selection show in their colour, with their name.

![Bruno's avatar at the top of the page, and his selection in the text](images/presence.png)

When a member closes the page or goes offline, their avatar and cursor disappear.

## Deleting a shared workspace

An owner can delete a shared workspace: in **Members and settings** › **General**, click **Delete the workspace…**, type the name of the workspace in **Type the name of the workspace to confirm**, then click **Delete the workspace**.

![Confirming the deletion of a shared workspace](images/delete-workspace.png)

Every member loses access to the workspace and its pages at once. It disappears from their list of workspaces, and its pages are removed from their devices, even those that are open. The administrator of the server can still restore it for 30 days ([Administration](administration.md#deleted-workspaces)); after that, it is erased for good with its pages and files.

The same happens on your devices when you leave a workspace or are removed from it: it disappears from the list, with its pages.

## Limitations

- A personal workspace cannot be shared, deleted or left.
- A workspace must keep at least one owner.
- You can add at most 20 members (or attempts) in 10 minutes, across all your workspaces. Beyond that, the message **Too many attempts, try again in a few minutes** shows; wait, then add the others.
- Members are not told when a workspace is deleted: it just disappears.
- Changes made offline in a workspace that was deleted meanwhile are lost.
- Commenters and readers see pages read-only, and cannot change the tree.
- Your own other tabs and devices do not show among the avatars.
