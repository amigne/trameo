# Offline work and synchronization

## Working without a network

The pages you open are kept on your device. When the server cannot be reached, the top of the page shows **Offline**: you can keep reading and writing those pages, and create new ones. Your changes are sent as soon as the connection is back (**Syncing…**, then **Synced**).

Files added offline wait on your device (“Waiting for the network · kept on this device”) and are sent when the connection is back.

![The status “Offline” at the top of the page](images/offline.png)

## Several devices and several people

The same page can be open on several devices, or by several members of a workspace at the same time: changes made on each side are merged, nothing is lost.

## After the server was restored

If your server was restored from a backup, a device that holds changes the server no longer has shows the window **The instance was restored**. It lists the **Changed pages** and the files not sent yet. Click **Download (Markdown)** to keep a copy of those changes, then **Continue**; or **Continue without downloading**. The device then starts again from the restored server.

## When the session ends

If your session ends while this device holds changes not sent yet (it expired, or you closed it from another device), they stay on the device and the sign-in screen says so. Sign in with the same account to send them. **Erase these changes** deletes them; signing in with another account deletes them too.

## Limitations

- A page never opened on this device is not available offline.
- Offline, search finds titles only, and the other places of a synced block cannot be listed.
- **Sign out** erases the copies kept on this device: wait for **Synced** before signing out, or changes not yet sent are lost.
- The window shown after a restore downloads the text of the changed pages; changes to databases and to the tree are not included.
