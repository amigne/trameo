# Notifications

Trameo tells you when something concerns you: someone mentions you in a comment, replies to you, or an administrator changes something that affects you. You choose where you are told, and what.

## The bell

**Notifications** in the sidebar shows how many are unread. Click it to see the latest ones.

![Notifications, opened from the sidebar](images/notifications.png)

Click a notification to open its page; a notification about a comment shows the discussion in the panel. **Mark all as read** clears the count.

An urgent notification is marked **Urgent**. When one of your channels keeps failing, a warning stays at the top of the list until it works again.

## Channels

A channel is a place where you receive notifications. Open your account (your name at the bottom of the sidebar, then **My account**), then the **Notifications** tab.

![The notification settings](images/notification-settings.png)

- **Bell**: the list in the sidebar. It is always on.
- **E-mail**: messages sent to the address of your account. It is shown as unavailable when the server cannot send e-mail.
- Notifications on your devices, from the browser or the installed app. See [Notifications on this device](#notifications-on-this-device).
- Push services that you add: ntfy, Gotify, Matrix, Telegram, Signal, Discord, Slack, Pushover and others. See [Push services](#push-services-ntfy-and-others).
- Webhooks that you add, for your own tools. See [Webhooks](#webhooks).

Each channel except the bell can be turned off with **On**.

**Send a test** sends a test notification to the channel at once, whatever you chose below, and says whether it went.

### E-mail at once or in a digest

Under **Delivery**, choose how e-mails go:

- **At once**: one e-mail per notification.
- **Hourly digest**: one e-mail per hour, with all the notifications of that hour.
- **Daily digest**: one e-mail per day, at the time you choose (8:00 by default), in your time zone.

Urgent notifications are still sent at once. Push services offer the same choice.

### Notifications on this device

Trameo can show notifications from your browser or the installed app, like other apps on your computer or phone, even when Trameo is in the background or closed.

1. Open your account, then the **Notifications** tab, on the device that should receive them.
2. Click **Receive notifications on this device**, then allow notifications when the browser asks.
3. Click **Send a test** on the new channel: a notification shows on the device.

Each device that receives notifications appears in the channels with its browser and system, for example "Firefox · Linux"; the one you are using is marked **this device**. Clicking a notification opens its page in Trameo. **Remove** stops notifications on that device, and so does **Sign out** in the browser. A device that can no longer receive them (the browser was reset, or notifications were turned off in it) is removed by itself.

A new device receives normal, high and urgent notifications.

On an iPhone or iPad, add Trameo to the Home Screen first (Share, then "Add to Home Screen"), open it from there, then turn notifications on. On a Mac, Safari supports them directly.

### Push services: ntfy and others

**Add a channel**, under the channels, adds a push service.

![Adding a ntfy channel](images/notification-channel-add.png)

To receive notifications on your phone with [ntfy](https://ntfy.sh):

1. Install the ntfy app on your phone (Android or iOS).
2. In the app, subscribe to a topic. On the public server `ntfy.sh`, anyone who knows a topic can read it: choose a long name that is hard to guess, such as `trameo-ana-x7k2p9`.
3. In Trameo, click **Add a channel**, give it a **Name** (for example "My phone"), and keep ntfy as the **Service**.
4. Under **Server**, keep `https://ntfy.sh`, or enter the address of your own ntfy server.
5. Under **Topic**, enter the same topic as in the app.
6. If your server requires it, enter an **Access token (optional)** (it starts with `tk_`).
7. Click **Add**, then **Send a test**: the notification shows on your phone.

For another service, choose **Other service (Apprise address)** and enter its address in the [Apprise format](https://github.com/caronc/apprise/wiki), for example `gotifys://gotify.example.org/token` or `tgram://bot-token/chat-id`. Services reached over the web are accepted, one service per channel.

The address is stored encrypted and is not shown again: the channel shows only the service and its server. **Change** gives the channel a new name or address; **Remove** deletes it.

**Title and link only** sends the title of each notification and the link to the page, without any text from your pages. It is advised for public services such as `ntfy.sh`. On ntfy and Gotify, the severity of a notification sets its priority.

A new push channel receives high and urgent notifications; change this under [What you receive](#what-you-receive).

### Webhooks

A webhook sends each notification to a web address that you choose, for your own tools or services that no push service covers. Click **Add a channel** and choose **Webhook** as the **Service**:

![Adding a webhook](images/notification-webhook.png)

- **Address (URL)**: where notifications are sent, by a `POST` request.
- **Headers (optional), one “Name: value” per line**: for example `Authorization: Bearer …` if the receiving service asks for a key.
- **Signing secret (optional)**: **Generate** makes one. Copy it into the receiving service at once: it is not shown again. A signed webhook is marked **signed** in the list.

The address, headers and secret are stored encrypted. **Send a test** sends a test notification. A new webhook receives notifications of all severities.

Each request carries a JSON body:

```json
{
  "version": 1,
  "kind": "notification",
  "sent_at": "2026-12-11T08:00:00+00:00",
  "recipient": { "id": "…" },
  "notifications": [
    {
      "event_type": "comments.mention",
      "title": "Ana mentioned you on “Trip”",
      "body": "Can you check the dates?",
      "severity": "normal",
      "link": "https://notes.example.org/p/…",
      "page_id": "…",
      "workspace_id": "…",
      "created_at": "2026-12-11T07:59:58+00:00"
    }
  ]
}
```

- `kind` is `digest` when several notifications are sent together (hourly or daily delivery).
- `severity` is `low`, `normal`, `high` or `urgent`.
- `link`, `page_id` and `workspace_id` are `null` when the notification is not about a page; `link` is also `null` when the server has no public address.
- With **Title and link only**, `body` is empty.
- `version` changes only if the format changes in an incompatible way.

With a secret, the request has a header `X-Trameo-Signature: t=<time>,v1=<signature>`. `<time>` is a Unix time in seconds; `<signature>` is the HMAC-SHA256, in hexadecimal, of `<time>.<body>` keyed with the secret, where `<body>` is the raw body of the request. To check a request, compute the same value and compare, and refuse times that are more than a few minutes old. In Python:

```python
import hashlib, hmac, time

def valid(secret: str, body: bytes, header: str) -> bool:
    fields = dict(part.split("=", 1) for part in header.split(","))
    signed = fields["t"].encode() + b"." + body
    expected = hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()
    fresh = abs(time.time() - int(fields["t"])) < 300
    return fresh and hmac.compare_digest(expected, fields["v1"])
```

The receiving service must answer with a `2xx` status. Otherwise the notification is tried again, then the channel is marked as failing.

## Watching pages

To be told when someone else changes a page, open its **Page actions** menu (**Folder actions** for a folder) and choose **Watch**. For a folder or a page with subpages, **Watch with its subpages** also covers every page below it. **Stop watching** ends it.

A page below a page watched with its subpages, or in a watched workspace, shows **Watched with “…”** or **Watched with the workspace** in its menu.

![The page menu, with Watch](images/watch-page.png)

A change to its content, title, icon, properties or tags, or a move, notifies you on the **Watched pages** row of **What you receive**. While you have not read it, further changes to the same page within an hour update that notification instead of making a new one.

In your account, the **Notifications** tab, **Watched pages** lists what you watch and lets you stop watching it. **Watch the whole workspace “…”** covers every page of the current workspace.

![The list of watched pages](images/watched-pages.png)

## Severity

Every notification has a severity: low, normal, high or urgent. Each kind of notification has its own; for example, a mention is normal and a reply is low.

## What you receive

The table **What you receive** has one row per kind of notification and one column per channel. In each cell, choose the severities you accept on that channel:

- **All**;
- **Normal and above**;
- **High and urgent**;
- **Urgent only**;
- **No notifications**.

A notification below what you accept on a channel does not reach it. By default, the bell accepts everything and e-mail accepts high and urgent notifications.

The **Failing channels** notification is always shown on the bell.

## Quiet hours

Turn on **Hold notifications during quiet hours, in your time zone**, then choose the hours with **From** and **To**. During them, notifications wait before going to your channels, and go when the quiet hours end. The bell still shows them at once.

With **Let urgent notifications through**, urgent ones are not held.

## What does not notify you

- What you did yourself.
- Pages you can no longer read: their notifications are not shown.

## Offline

Notifications and their settings need the network.

## Limitations

- E-mails go to the address of your account only.
- Push services and webhooks on your local network work only when the administrator allows it.
- Push services, webhooks and notifications on devices are unavailable when the server has no secrets key.
- Notifications on a device need Trameo to be opened at a secure address (https).
- E-mails contain a link to the page only when the server is set up for it.
- Notifications are kept 90 days.
