# ADR 0041 — Native clients: Windows and Android

- **Status**: accepted
- **Date**: 2026-12-11
- Implements [amigne/trameo#91](https://github.com/amigne/trameo/issues/91) (Windows) and [#92](https://github.com/amigne/trameo/issues/92) (Android, phone layout). Builds on the personal access tokens (ADR 0037).

## Context

Trameo needs a Windows application: installed like any desktop application, opening and editing pages offline, and syncing with the person's own server. The architecture plans Tauri 2 around `apps/web`, so that Windows, Android and later iOS share one code base.

The web app counts on being served by the server: relative addresses (`/api/v1/…`) everywhere, including images, file uploads (`XMLHttpRequest`) and downloads, plus a `trameo_session` cookie. An application that loads the server's page would get all of that, but would not open without a network. An application that ships the page opens offline, but then sits on another origin than the server.

## Decision

### The application ships the web app and serves it itself

`apps/desktop` is a Tauri 2 application. It embeds the build of `apps/web` and serves it on its own protocol, `trameo://` (seen by WebView2 as `http://trameo.localhost/`). The page, its local copies (IndexedDB) and its preferences therefore live on a fixed origin of the device, available without a network.

The page learns it runs in the application from `window.__TRAMEO_NATIVE__`, set before it loads.

### The page has a Content-Security-Policy (#289)

The application sends with every asset of the web app the policy Caddy gives browsers (`script-src 'self'`, `object-src 'none'`…), with one difference: `connect-src` also allows `ws:` and `wss:`, since sync opens a WebSocket to the server the person chose, known only at run time. The same policy is set in `tauri.conf.json` (`app.security.csp`). A script injected into the page cannot load from elsewhere, while the relay adds the device's token to its requests.

### `/api/` is relayed, with the device's token

The same protocol relays every `/api/…` request to the server the person chose, in Rust, adding `Authorization: Bearer trm_…`. The rest of the web app keeps its relative addresses and works unchanged: requests, images, uploads and downloads.

- The relay drops cookies both ways, and the page's `Origin`: the server sees a request carrying a token alone, exempt from the origin check (ADR 0037).
- Unreachable server: `502 server_unreachable`; the web app then opens with its local copies, as in a browser offline.
- Since the page never calls the server across origins, no CORS is needed.
- Responses are relayed in one piece: the answers of the assistant appear at once instead of word by word.
- **Android**: its WebView gives the application's protocol no request body. A script set before the page sends the `/api/…` and `/native/…` requests that may carry one through the application's IPC instead (the `relay_request` command), which relays them the same way and answers with an ordinary response. Bodies cross the IPC as base64 text (#551).
- **Module files** (`/api/v1/modules/files/…`, #108): their address carries the package's checksum, so the relay keeps a copy of each one on the device and serves it from there. Modules then load without network, and a copy never goes stale. Only one version of each module is kept, and none once the device signs out or connects to another server (#577).

### Where the device keeps its data

The server address and the device's token are in `connection.json`, in the application's configuration directory (`app_config_dir`): `%APPDATA%\io.github.amigne.trameo\` on Windows, the application's private storage on Android. The copies of module files are in `modules/` beside it. The copies of documents are the WebView's own (IndexedDB), as in a browser.

### Signing in creates a token for the device

The application adds a sign-in screen with the address of the server. It talks to the relay at `/native/…`:

- `GET /native/state`: the server the device is connected to, if any.
- `POST /native/connect` (`server`, `email`, `password`): checks that a Trameo server answers (`/api/v1/instance`), then calls `POST /api/v1/auth/device`. The server checks the password within the sign-in limits, like `/auth/login`, and creates a **read-write token for every workspace, without expiry**, named after the device: "Trameo for Windows (LAPTOP-ANA)". The person sees it under **My account → API tokens**, and can revoke it there.
- `POST /native/disconnect`: `DELETE /api/v1/auth/device` revokes the token the request carries and closes its sync connections; the application forgets it even when the server does not answer.

An account with a temporary password chooses its own in a browser first (`password_change_in_browser`): a token never acts for such an account (ADR 0037).

The page never sees the token. The application keeps the server and the token in `connection.json`, in its configuration folder (`%APPDATA%\io.github.amigne.trameo` on Windows), which only the person's account can read. When the server refuses the token (revoked from the browser), the web app signs out and the application forgets it.

### Sync with a ticket

A WebSocket cannot carry an `Authorization` header, and the relay cannot carry a WebSocket. Before each connection, the web app asks for a ticket (`POST /api/v1/sync/ticket`, with a token only) and opens `wss://<server>/sync?ticket=trs_…` directly.

- A ticket is kept in the server's memory, lasts one minute and opens one connection.
- The connection runs as the token: its workspaces and access limit the documents (ADR 0037), and it is checked against the token every five minutes, like a session.
- A WebSocket with a ticket and no session cookie is exempt from the origin check: its page is served by the application, and the ticket is a secret no browser adds by itself.
- Ticket refused (`401`): the token is no longer valid, the client stops; network failure: it retries as usual.

### What stays in a browser (#352)

The device token is a personal access token: the administration of the instance and the security pages of an account (password, devices, tokens, deleting the account) refuse it (ADR 0037). Instead of an error, the application shows what is done in a browser only, with a link to the same window on the server (`/?settings=admin`, `/?settings=account&tab=…`), opened in the person's browser; the web app opens the window that the address asks for, then takes the parameters out of it. Giving device tokens these rights, with the conditions it needs (a kind of token, an expiry, a protected storage), is left to #354.

### Same version as the server (#353)

Until 1.0.0, a native client and its server run the same version: the application ships its own web app, which a server of another version may not answer as it expects. The application sets its version next to its platform (`window.__TRAMEO_NATIVE__.version`, from `CARGO_PKG_VERSION`); once signed in, the web app compares it with the server's (`GET /api/v1/instance`) at each start and, when they differ, shows a bar above the page with both versions. A root error boundary shows what went wrong and **Reload** instead of an empty window. From 1.0.0 on, a client works with older servers of its major version and the other way round.

### Links, downloads

Links to other sites open in the default browser. Downloads (exports, attachments) go through WebView2's usual download bar.

### Installer, updates, signing

- **Installer**: NSIS, per user (no administrator rights), English and French. WebView2 ships with Windows 10 and 11; the installer fetches it when it is missing.
- **Builds**: the CI builds the installer on Windows for each pull request (artifact). A release (`vX.Y.Z` tag) attaches `Trameo-X.Y.Z-windows-x64-setup.exe` to the GitHub release.
- **Updates**: not automatic for now; a new version installs over the previous one and keeps the connection and the local copies.
- **Signing**: the installer is not signed for now. Windows SmartScreen warns on first launch ("More info → Run anyway"); the user documentation says so.

### Android (#92)

The same application builds for Android: `src/lib.rs` holds the application (`tauri::mobile_entry_point`), `src/main.rs` only starts it on the desktop. WebView on Android reaches the custom protocol over `http://trameo.localhost/`, like WebView2.

- **Device name**: the model of the phone (`ro.product.model`): "Trameo for Android (Pixel 9)".
- **Links**: Android's WebView opens no new window, so a script set before the page turns links to other sites into navigations, which the application sends to the browser.
- **No backup, no device transfer** (#472): the built manifest sets `android:allowBackup="false"` (Android 11 and older) and extraction rules that exclude every domain (`apps/desktop/android/data_extraction_rules.xml`, Android 12 and later). The device token and the copies of documents stay on the device; `scripts/android-apk-build.sh` checks that the APK carries the rules.
- **Token encrypted with the Android Keystore** (#634): on Android, `connection.json` holds the token encrypted with AES-256-GCM under a key of the Android Keystore (StrongBox when the device has one), which never leaves it and is not in backups (`android/TokenVault.kt`, called through JNI from `src/keystore.rs`). A token kept in clear by an older version is encrypted at the next start; a key lost or invalidated signs the device out (sign-in screen); signing out deletes the key. Windows keeps the token in clear in the user's profile.
- **Server over HTTPS only**: Android refuses plain-text WebSockets by default; the relay itself would accept HTTP, sync would not.
- **Downloads**: Android's WebView downloads nothing without code of its own on the Java side: exports and attached files are downloaded from a browser for now.
- **Build**: the Android project (`src-tauri/gen/android`) is generated by `tauri android init` at each build, not kept in the repository; `scripts/android-apk-build.sh` then builds an APK for 64-bit ARM phones (Android 7+), and `scripts/android-apk-sign.sh` signs it. Only the signing step of the release workflow gets the signing key; CI runs sign with a key made for the run (#540).
- **Signing**: with the key in the repository's secrets (`ANDROID_KEYSTORE`, base64 of a keystore whose key alias is `trameo`, and `ANDROID_KEYSTORE_PASSWORD`). A release attaches the APK only when signed with that key: Android installs an update only over an APK signed with the same key. Without the secrets, the CI signs a test APK with a key made for the build.

### Phone layout (#92)

Below 768 pixels wide (a phone, in the application or in a browser), the sidebar is a drawer over the page: closed at first, opened with **Expand the sidebar**, closed again by any navigation or a tap beside it. The rest of the interface already fits a narrow screen (account windows with a list of tabs, menus within the screen, tables scrolling sideways).

## Consequences

- One code base for the browser and the application; the server only gains three routes (`/auth/device` twice, `/sync/ticket`) and the ticket check on `/sync`.
- Android reuses the relay and the tickets unchanged.
- Releases need the Android signing key in the repository's secrets, kept safe: a lost key means the next APK cannot update installed ones.
- The installer is unsigned and does not update itself: to be revisited with a signing certificate and Tauri's updater.
- The assistant's answers are not streamed in the application.
