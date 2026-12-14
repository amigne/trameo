# Desktop application (Windows)

Trameo for Windows is an application installed on your computer. It shows the same interface as the browser, opens without a network, and synchronizes with your Trameo server.

## Installing

1. Download `Trameo-<version>-windows-x64-setup.exe` from the page of the Trameo release (ask the administrator of your server which version to take).
2. Open the file. Windows may warn that the application comes from an unknown publisher: click “More info”, then “Run anyway”.
3. The installer needs no administrator rights. Trameo then appears in the Start menu.

Windows 10 and 11 are supported.

## Connecting to your server

At the first launch, the window **Connect to a server** asks for:

- the **Server address**: the address you use in the browser, for example `notes.example.org`;
- your **Email address** and your **Password**.

Click **Sign in**. The application then opens your workspaces as in the browser.

![Connecting the desktop application to a server](images/desktop-connect.png)

Each computer where you sign in appears in your account, under **My account** → **API tokens**, with the name of the computer, for example “Trameo for Windows (LAPTOP-ANA)”. Click **Revoke** there, in a browser, to sign a lost or sold computer out.

If the administrator gave you a temporary password, choose your own password in a browser first, then sign in in the application.

## Working offline

The application opens even without a network, with the pages kept on the computer. The top of the page shows **Offline**; your changes are sent when the server can be reached again (**Synced**). See [Offline work and synchronization](offline-and-sync.md).

## Done in a browser

The administration of the instance, and in **My account** the tabs **Password**, **Devices**, **API tokens** and **Delete my account**, are done in a browser only. In the application, they show a short explanation and **Open in the browser**, which opens the same window of Trameo in your browser.

![In the application, the administration points to the browser](images/desktop-browser-only.png)

## Links, downloads and signing out

- Links to other sites open in your usual browser.
- Exports and attached files are saved in your Downloads folder.
- **Sign out** (under your name at the bottom of the sidebar) disconnects the computer from the server and erases the pages kept on it: wait for **Synced** first.

## Updating

Download the installer of the new version and open it: it replaces the previous version and keeps your connection and your pages.

Use the application of the same version as your server. When they differ, a bar at the top of the window says so, with both versions; close it with **Close** until the next start.

![The application warns that the server runs another version](images/desktop-version-warning.png)

## Limitations

- The application does not update itself.
- The installer is not signed: Windows shows a warning at installation.
- The answers of the AI assistant appear all at once, not word by word.
- One server and one account at a time.
- A new account, an invitation or a forgotten password are handled in the browser.
