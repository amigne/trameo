# Pages

Everything you write in Trameo lives in pages. A page can hold other pages, its subpages, and they all appear in the tree of the sidebar.

## Creating a page

- At the bottom of the tree, click **New page**: the page is created at the root of the workspace.
- To create a subpage, hover a page in the tree and click its “+” button, or choose **Add a subpage** in **Page actions** (“⋯” at the top right of the page).
- In a folder, use **New page in this folder**.

A new page opens with its title selected: type it, then press <kbd>Enter</kbd> (or the down arrow) to go to the content. A page without a title shows **Untitled**.

## Title, icon and cover

### Icon

Hover the title and click **Add an icon**, or click the current icon to change it. The picker has three tabs:

- **Emojis**: search an emoji by name, in the language of the interface; the most recent ones come first. The **Skin tone** button chooses the tone of the emojis that have one.
- **Icons**: search an icon by its English name, and choose its color with **Icon color**.
- **Image**: **Upload an image**, or paste or drop it on the tab. It is cropped to a square; an SVG image is drawn again, sharp. **Images of the workspace** offers again the images other pages already have as icon.

**Remove** takes the icon away.

![The icon picker](images/icon-picker.png)

### Cover

Hover the title and click **Add a cover**. In the **Gallery** tab, click:

- a color or a gradient, or one of the **Photos** shipped with Trameo (hover a photo to see its author);
- or one of the **Images of this workspace**: the images its pages already show, most recent first. **Search the images** finds one by name. The image is used as it is, without being sent again.

![The gallery of covers](images/cover-gallery.png)

In the **Upload** tab:

- **Upload an image** from your device, or paste or drop an image in the window (advised width: 1500 pixels at least);
- or type the address of an image on the web (it must start with `https://`) and click **Confirm**.

Hover the cover to change it:

- **Change the cover** picks another image;
- **Reposition**: drag the image, or use **Move the image up** and **Move the image down**, then **Save the position** (or **Cancel**);
- **Remove the cover** takes it away.

### Description

Under the title, click **Add a description…** to write a short summary of the page.

### Aliases

Aliases are other names of the page: search finds the page by them, and they are offered when you link to a page with `[[`. To add one, choose **Add an alias** in **Page actions**, type the name and press <kbd>Enter</kbd>. To remove an alias, click the cross next to it.

## Page width

In **Page actions**, **Page width** sets how wide the content is shown: **Narrow** (by default), **Wide** or **Full width**.

![The width of the page, in the page actions](images/page-width.png)

## Locking a page

The padlock at the top right of the page locks and unlocks it in one click: open when the page can be edited, closed when it is locked. **Lock the page** in **Page actions** does the same.

A locked page is protected against accidental changes: typing in it changes nothing, and the closed padlock lights up a moment. Click the closed padlock, or **Unlock the page** in **Page actions**, to edit it again. A locked page can still be moved or renamed in the tree.

Members who cannot edit the page see a closed padlock when it is locked, without being able to unlock it.

![A locked page, with the closed padlock at the top right](images/locked-page.png)

## Review dates

To check a page again later, choose **Set a review date…** in **Page actions**. Choose the day in **Review on**, how often after that in **Then** (**Once**, **Every week**, **Every month**, **Every 3 months**, **Every 6 months** or **Every year**), and the member reminded in **Reviewer**, then **Save**.

![Setting the review date of a page](images/review-date.png)

From that day on, the page shows that it was due for review. **Mark as reviewed** moves the review date forward by the chosen interval, or removes it after a review done **Once**.

![A page due for review](images/review-due.png)

On the review day, the reviewer receives a [notification](notifications.md) on the **Reviews due** row of **What you receive**.

**Pages to review**, in the menu of the workspace (its name at the top of the sidebar), lists the pages with a review date, the earliest first; those due are marked. **Remove the review date** in the review date window removes it.

## Copying the link of a page

To send a page to another member of the workspace, choose **Copy link** in **Page actions**, or in the menu of the page in the tree. The message “Link copied” confirms it: paste the link in a message or another application. Folders and databases have **Copy link** too, in their actions menu.

The link keeps working when the page is renamed or moved. Opening it shows the page to members of its workspace only.

![The menu of a page in the tree, on Copy link](images/copy-link.png)

### Copying the link of a block

To point at one place of a page (a paragraph, a list item, an image, a table…), select the block with its “⋮⋮” handle, then click **Copy link to block** in the bar that appears over it. The message “Link copied” confirms it.

Opening the link shows the page, scrolls to the block and highlights it briefly. The link keeps working when the block is edited or moved within the page, and when a heading is renamed. If the block was deleted, the page opens at the top with the message “The linked block is no longer in this page.”

Copying the link of a block is offered on pages you can edit.

![A block selected with its handle, on Copy link to block](images/copy-block-link.png)

## Linked pages

Click the link button at the top right of a page to open **Linked pages** beside it:

- **Linked from**: the pages that link to this page, with the text around each link;
- **Links to**: the pages this page links to.

A link to a block or a heading of the page counts as a link to the page. The pages of a relation column count too, marked “relation”: untick **Include relation columns** to leave them out. Click a page to open it. Pages in the trash, and pages you cannot read, are not listed. Offline, the panel shows the lists it last received.

![The linked pages of a page](images/linked-pages.png)

## Graph of the pages

**Graph** in the sidebar draws the pages and databases of the workspace as dots, and the links between them as lines. The more links a page has, the bigger its dot. Point at a page to light up its neighbours; click it to open it. Drag a page to move it, drag the background to move around, and zoom with the wheel or the buttons at the bottom right.

- **Folder** and **Tag** keep only the pages of a folder, or carrying a tag.
- **Include relation columns** adds the links made by relation columns.
- **Show pages without links** adds the pages that link to no page and that no page links to.

To see the neighbourhood of a page, choose **Show in the graph** in its menu: the graph is centred on it, with the pages it is linked to up to the chosen **Depth** (1 to 3). **Show the whole workspace** goes back to all the pages. Offline, the graph uses the links it last received.

The graph shows at most 2,000 pages: beyond that, only the most linked ones, as the count at the top right says. **Folder**, **Tag** or **Show in the graph** show the others.

![The graph of the pages of a workspace](images/graph.png)

## Duplicating a page

Choose **Duplicate** in **Page actions**, or in the menu of the page in the tree. The copy, titled “<title> (copy)”, goes right after the original and opens. It has the same content, icon, cover, description, properties and tags. **Duplicate with subpages**, offered when the page has some, copies its subpages too, at every level, with the databases among them and their rows.

In the copy:

- attached files and images are the same as in the original;
- a synced block stays synced with the original;
- with subpages, a link to one of the copied subpages, or a database shown in the page, leads to its copy.

A row of a database is duplicated the same way, from its page: the copy goes in the same database, with the same values.

![The menu of a page in the tree, on Duplicate with subpages](images/duplicate.png)

## The tree of pages

### Opening and folding

Click a page to open it. The arrow to the left of a page that has subpages folds or unfolds them. The open page is always visible: its parents are unfolded.

With the keyboard, once a page of the tree has the focus:

| Keys                                                      | Action                           |
| --------------------------------------------------------- | -------------------------------- |
| <kbd>↑</kbd> <kbd>↓</kbd>, <kbd>Home</kbd> <kbd>End</kbd> | Move between pages               |
| <kbd>→</kbd> <kbd>←</kbd>                                 | Unfold or fold, go to the parent |
| <kbd>Enter</kbd> or <kbd>Space</kbd>                      | Open the page                    |
| <kbd>F2</kbd>                                             | Rename                           |

### The menu of a page in the tree

Hover a page and click its “⋯” button:

- **Add a subpage**, **Add a subfolder**, **Add a database**;
- **Rename** (or double-click the page, or press <kbd>F2</kbd>), then <kbd>Enter</kbd> to confirm or <kbd>Esc</kbd> to cancel;
- **Add an icon…** or **Change the icon…**;
- **Tags…**;
- **Copy link**;
- **Duplicate**, and **Duplicate with subpages** (for a database, **Duplicate without rows** and **Duplicate with rows**);
- **Move to the trash**.

If your role only allows reading, the menu only offers **Copy link**.

![The menu of a page in the tree](images/tree-menu.png)

### Moving pages

- Drag and drop a page in the tree. Dropped on the upper or lower edge of another page, it goes before or after it; dropped in the middle, it becomes its subpage.
- Or choose **Move to…** in **Page actions**: search the destination page, folder or database, or choose **Root of the workspace**.

A page moves with its subpages.

### Moving or copying to another workspace

In **Move to…**, choose another workspace you can write to in the list at the top, then the destination page or folder, or **Root of the workspace**. A confirmation says what follows, then:

- **Move** takes the page and its subpages to the other workspace and deletes them from this one. Links from pages left here point to the new pages.
- **Copy** puts a copy there and keeps the original here.

![Moving a page to another workspace](images/move-to-workspace.png)

What follows: content, title, icon, cover, properties, tags, attachments and the rows of a database; on a move, also comments, the lock and the review date. Properties and tags are matched by name in the other workspace, and created there if missing. In the other workspace, the pages get the day of the move as their creation date.

What does not follow: page history, watchers and automations bound to the pages. Synced blocks are copied: they are no longer synced with the pages left in this workspace.

Limitations:

- you need to be online;
- moving needs the right to delete the pages here, and both moving and copying need the right to write in the other workspace;
- a database of the other workspace cannot be the destination;
- at most 2000 pages at once.

### Selecting several pages

Hold <kbd>Ctrl</kbd> (<kbd>⌘</kbd> on a Mac) and click pages to add them to the selection, or hold <kbd>Shift</kbd> to select a range. A bar shows how many pages are selected:

- **Move…** moves them all to the same destination;
- **Trash** moves them all to the trash;
- **Cancel the selection** (or <kbd>Esc</kbd>) empties the selection.

You can also drag a selection in the tree.

![Two pages selected, and the bar of the selection](images/select-pages.png)

## Cleaning up the workspace

In the menu of the workspace, choose **Clean up the workspace…**. It lists:

- **Possible duplicates**: pages with the same title (case and spaces ignored). Choose the page to keep, then **Merge into the page kept**: the content of the others is added at the end of it, their links, relations and subpages lead to it, and they go to the trash. **Not duplicates** hides the group;
- **Dead links**: links to a page that was deleted, or that is in the trash. **Open** goes to the page holding the link; for a page in the trash, **Restore the page** brings it back;
- **Orphan pages**: pages at the root, without subpages, that no page links to. **Move to the trash** removes one.

![Cleaning up the workspace](images/cleanup.png)

Clicking a page opens it. **Dismiss** hides an item for every member; **Show dismissed items again** lists them all again. Templates, rows of databases and scratchpad notes are left out. Editors and owners can clean up a workspace.

## The trash

**Move to the trash** (in **Page actions** or in the menu of the tree) deletes a page with its subpages. A page in the trash can still be opened: a banner says so and offers **Restore** and **Delete for good**.

Open **Trash** at the bottom of the sidebar to see every deleted item:

- **Restore** puts the item back where it was;
- **Delete for good** erases it, after a confirmation;
- **Empty the trash** erases every item, after a confirmation.

![The trash](images/trash.png)

### Empty items

An empty item is deleted for good instead of going to the trash:

- a page with no title and nothing in it: no content, icon, cover, tags, property values, comments or subpages;
- a folder that holds nothing, whatever its title, with no icon and no **Template of new pages**;
- a database with no title, no row, and no column or view added.

A message confirms the deletion, with **Undo** for 15 seconds; the item is erased once the message is gone. When several items are deleted together, each empty one is erased and the others go to the trash.

![The message of an item deleted for good, with Undo](images/deleted-for-good.png)

An empty item is erased even when Trameo is closed or reloaded before the message is gone: at the next start, or by another device of a member who may edit the workspace. Deleted offline, it is erased once Trameo is back online, if it is still empty; an item found with content stays in the trash. An item restored from the trash, or changed in the meantime, is never erased. Until it is erased, an empty item is not shown in the trash.

## Exporting and printing a page

**Page actions** also offers **Export as Markdown**, **Export with the files (.zip)** and **Export as PDF** (or **Export as PDF (print)**). They are described in [Exporting](export.md#exporting-a-page).

## Limitations

- An item deleted for good cannot be brought back.
- A duplicated page does not keep the review date of the original.
- Folders cannot be duplicated.
- Without a network connection, a duplicate only gets the content of the pages already opened on this device; a message says when some content could not be copied.
- If your role in a workspace only allows reading, pages are read-only: the message “Read only: your role in this workspace does not allow changing pages.” is shown, and the tree cannot be changed. Commenters see pages read-only too, and can [comment](comments.md) on them.
- Search an icon by its English name, whatever the language of the interface.
- An image icon does not move: an animated image keeps its first frame.
- A cover given by address must be a PNG, JPEG, GIF, WebP or AVIF image of at most 10 MB; otherwise “Cover image unavailable” is shown. It is shown only while connected to the server.
