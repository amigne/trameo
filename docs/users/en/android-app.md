# Android application

Trameo for Android shows your pages on your phone, opens without a network, and synchronizes with your Trameo server.

## Installing

1. On the phone, download `Trameo-<version>-android-arm64.apk` from the page of the Trameo release (ask the administrator of your server which version to take).
2. Open the file. Android asks to allow installing applications from this source (your browser or your file manager): allow it, then install.
3. Trameo then appears among your applications.

Android 7 or later is required, on a 64-bit phone.

## Connecting to your server

At the first launch, the window **Connect to a server** asks for the **Server address**, your **Email address** and your **Password**, as in the [desktop application](desktop-app.md). Tap **Sign in**.

The phone appears in your account, under **My account** → **API tokens**, with the model of the phone, for example “Trameo for Android (Pixel 9)”. Tap **Revoke** there, in a browser, to sign a lost phone out.

The connection is kept on the phone, encrypted with a key that the phone's secure hardware holds and never gives out. If the application's data is cleared, or the phone's security settings change this key, the application asks you to sign in again.

![Connecting the application to a server](images/phone-connect.png)

## On a phone screen

Trameo stays between the status bar and the navigation bar of the phone, and above the keyboard, upright or sideways. The areas behind these bars take the background of the light or dark theme.

The sidebar is hidden: tap **Expand the sidebar** at the top left of the page to open it over the page. It closes when you open a page, or when you tap beside it.

![Trameo on a phone, the sidebar open](images/phone.png)

The rest of Trameo works as on a computer: the “/” menu to insert blocks, databases (swipe a table sideways), search, comments and your account settings.

## Done in a browser

The administration of the instance, and in **My account** the tabs **Password**, **Devices**, **API tokens** and **Delete my account**, are done in a browser only. In the application, they show a short explanation and **Open in the browser**, which opens the same window of Trameo in your browser.

## Working offline

The application opens even without a network, with the pages kept on the phone. Your changes are sent when the server can be reached again (**Synced**). See [Offline work and synchronization](offline-and-sync.md).

## Updating

Download the APK of the new version and open it: it replaces the previous version and keeps your connection and your pages.

Use the application of the same version as your server. When they differ, a bar at the top of the window says so, with both versions; close it with **Close** until the next start.

## Limitations

- The server must be reached over HTTPS.
- Exports and attached files cannot be downloaded from the application: use a browser.
- The application does not update itself.
- One server and one account at a time.
- Links to other sites open in the browser of the phone.
- Android backups and transfers to a new phone do not include the application's data: connect the new phone to your server again.
