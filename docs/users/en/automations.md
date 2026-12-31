# Automations

An automation does work for you when something happens in a workspace: a page is created in a folder, a property changes, or you start it yourself. It then runs steps one after another: create a page from a template, insert content, set properties, check tasks, add tags, move a page, send a notification.

The owners of a workspace see and change all its automations. An owner can also allow an editor to **Manage automations** ([Workspaces and sharing](workspaces-and-sharing.md#members-and-roles)): that editor creates automations, and runs, changes, pauses and deletes those they are the author of. They see the others, but not their settings or their run log, and cannot change them.

![Allowing an editor to manage automations](images/automation-managers.png)

## The list

Open the workspace menu at the top of the sidebar, then **Members and settings**, then the **Automations** tab.

![The automations of a workspace](images/automations.png)

Each automation shows its trigger, its state and its last run. Its menu offers:

- **Run now**: starts it at once, with you behind the run.
- **Edit** and **Run log**.
- **Pause** and **Resume**.
- **Become its author**: the automation then acts with your rights when nobody is behind a run.
- **Duplicate** and **Delete**.

An automation is **Suspended** when it failed too many times in a row, when it was started too often, or when its author can no longer manage it (they left, changed role, or lost **Manage automations**). The list says why. **Resume** starts it again; for an author who left, **Become its author**.

## Building an automation

**New automation** opens the editor.

![The automation editor](images/automation-editor.png)

1. Give it a **Name**.
2. Under **When**, choose the **Trigger**:
   - **Run manually**: only **Run now** starts it.
   - **Page created**: in the whole workspace, or **In the folder** you choose, **Including its subfolders** if you tick it.
   - **Property changed**: a **Property** of a page or a database row, optionally only **From** or **To** a value (case is ignored). Templates never start an automation.
   - **Incoming webhook**: another service starts it by calling its secret URL (see [Starting from another service](#starting-from-another-service)).
   - **Schedule**: **Every** **Day**, **Week** (on a **Day of the week**) or **Month** (on a **Day of the month**) at a **Time**, or following a **Cron expression** (see [Schedules and dates](#schedules-and-dates)).
   - **Date reached**: a date **Property** of a page or a database row reaches a moment: **On the date**, or some **Days before** or **Days after**, at a **Time**.
3. Under **Then**, **Add a step**:
   - an action, with its settings;
   - **Condition (if / then / else)**: the steps under **Then** run when the condition holds, those under **Otherwise** when it does not. **Add a condition** lets you require **All the conditions** or **Any of the conditions**.
4. **Save**. If someone else changed the automation since you opened it, Trameo asks before it replaces their version with yours.

The arrows move a step up or down; the bin removes it.

### Variables

The braces button next to a text inserts a variable, replaced when the step runs: the data of the trigger (the page, its title, the property and its values before and after), what earlier steps produced (such as the page a step created), **Today's date** and **Current time**. For example, a step that creates a page gives `{{steps.create_page.page_id}}` to the steps after it.

### Calling a webhook

The **Call a webhook** action sends an HTTP request to an outside service (n8n, Zapier, your own application…):

- **URL** and **Method** (POST by default).
- **Headers**: one per line, `Name: value`, for example an API key.
- **Body (JSON)**: variables may be used in its values, for example `{"title": "{{trigger.title}}"}`. A value that is only a variable keeps its type (a number stays a number). Empty: the body describes the run (the automation, the run, the trigger data and the outputs of earlier steps).
- **Signing secret**: optional. Each request is then signed as the [webhooks of notifications](notifications.md#webhooks) are, and the receiver can check it the same way.

![A step that calls a webhook](images/automation-webhook.png)

The steps after it get the status (`status`) and the response (`response`) of the call: `{{steps.<step>.response.id}}` is the `id` field of a JSON response. The run log shows the HTTP status of each call. A receiver that is busy or unreachable is called again a few times; an address on the server's local network is refused unless the administrator allows it.

### Running an AI agent

The **Run an AI agent** action gives a task to the AI and writes its answer in a page: a weekly digest, a summary of a folder, a list of open tasks…

- **Task**: what the agent does, as you would ask the [assistant](ai-assistant.md). Variables may be used.
- **Pages it reads**: a page or folder, with its subpages. Empty: the agent reads no page.
- **Where it writes**: **At the end of a page**, **In place of a page's content**, or **In a new page**. For a page, **The page** (empty: the page of the trigger); for a new page, its folder, template and title (variables may be used, such as `{{date}}`).

![A step that runs an AI agent](images/automation-ai-agent.png)

The answer is written as is, without review; the page history shows it as written by the automation. The agent uses the AI keys and quota of the automation's author, and reads only what the author can read. When it acts for someone else — for example a person who clicks its button — it reads only what both the author and that person can read. The steps after it get the page (`page_id`) and the answer (`text`); the run log shows the tokens used. A provider that is busy or unreachable is tried again a few times.

### Schedules and dates

![An automation that runs every Monday at 9:00](images/automation-schedule.png)

A **Schedule** or a **Date reached** counts in the **Time zone** of the trigger, your own by default. Without a **Time**, a schedule runs at 9:00, and a date at the time it carries, or at 9:00.

- A schedule runs at each occurrence. An occurrence missed while the server was stopped runs once when it starts again, however many were missed.
- A date reached starts the automation once per page or row. If the date changes, the automation starts again on the new date. The run gets the page (`{{trigger.page_id}}`, `{{trigger.title}}`) and the date.
- A day of the month that a month does not have (the 31st in April) is that month's last day.

No person is behind these runs: they act with the rights of the automation's author.

### Starting from another service

With the **Incoming webhook** trigger, another service (a form, a monitoring tool, a script…) starts the automation by sending a request to its secret URL.

![An automation started by an incoming webhook, with its URL](images/automation-incoming-webhook.png)

1. Save the automation, then click **Create the URL**. Copy the URL: it is shown only once. **New URL** makes another one; the previous one stops working.
2. The other service sends a `POST` request to this URL, usually with a JSON body:

   ```bash
   curl -X POST "https://notes.example.org/api/v1/hooks/th_…" \
     -H "Content-Type: application/json" \
     -d '{"subject": "Printer B2 is out of paper"}'
   ```

3. The body is available to the steps as `{{trigger.body}}`: for example, a **Create a page** step with the title `Request: {{trigger.body.subject}}`. A form body works too, and the query string is in `{{trigger.query}}`.

**Check** adds a second safeguard besides the secret URL:

- **A signature of the body**: the service signs each request with the **Signing secret**, as the [webhooks of notifications](notifications.md#webhooks) are signed.
- **An API token**: the request carries `Authorization: Bearer <token>`, an [API token](getting-started.md#api-tokens) with write access of a member who can edit the workspace; a token limited to some workspaces must include this one. That member is shown as the person behind the run.

The call is answered at once: `202` with `"accepted": true` when the run starts, or `"accepted": false` and the reason (the automation is paused, or ran too often). A wrong URL, signature or token is refused (`403`). The body is limited to 64 KB. The run acts with the rights of the automation's author, and appears in the **Run log**.

### When a step fails

**Add an error handler** under an action, then add the steps that run **If this step fails** (for example, a notification with the **Error message**). The run then goes on with the next step. Without a handler, the run stops there.

A step that failed because of the network or the server is tried again a few times before it counts as failed.

### Without a network

Each step says whether it can run **Offline too** or needs the network (**Online only**). When an automation mixes both, **Without a network** lets you choose whether it waits for the network to run everything, or runs on the device what can run there.

A button clicked without a network runs its automation on your device, if the device has shown the button online before:

- When every step can run offline, the whole run happens on the device. **Run finished** appears as usual.
- When the automation runs on the device what can run there, the device runs the steps up to the first one that needs the network, and the button shows **Finishes when the network is back**. The server goes on from that step when the device is online again (for example, it sends the notification about the page the device created).
- When the automation waits for the network, nothing runs before the device is online again; the server then runs it entirely.

![A button run without a network, finishing when the network is back](images/automation-offline.png)

Each run is sent to the server once the device is back online, and appears in the **Run log** with the device. It is never run twice. If the network drops while a click is being sent, the button says that the automation may have run: check before clicking again. Automations started by a change (a page created, a property changed) run on the server, once the change reaches it.

## Buttons

A **Button** block (`/button` in a page) runs an automation when someone clicks it.

![A button in a page, with its settings](images/automation-button.png)

The gear next to the button opens its settings:

- **Label**, **Icon** and **Style** (**Filled** or **Outlined**). Without a label, the button shows the name of its automation.
- **Automation**: the automation it runs. Choosing it needs the network. The owner of the workspace can choose any of the automations started by a person, and a member who manages their own automations one of theirs: **Run manually** and page triggers, not schedules, dates or incoming webhooks.
- **Who can click**: **Editors of the page** (the default), or **Everyone who can read the page**.

The run acts with the rights of the person who clicks, and its trigger data is the page. After a click, the button says whether the run is going, done or failed; the owner of the workspace gets a link to the run log.

A button is disabled, with the reason on hover, when you cannot use it, when its automation is paused, suspended or deleted, when its automation is a schedule, a date or an incoming webhook, when its automation must be chosen again, or, without a network, when this device has never shown it online.

An automation must be chosen again in the settings of its button when the person who chose it no longer manages it. The buttons placed before version 0.4.3 keep working until their automation is edited: choose it again then, with **Choose this automation again**. A copy of a button in another page, for example a page made from a template, asks before it runs and shows the name of the automation. With **Choose this automation again** in its settings, the copy no longer asks. A button also asks when an automation it ran before is written back in it. Anyone who can edit the page of a button can change its label, or put back a button removed from it.

In a Markdown export, a button becomes its label.

## Run log

**Run log** lists the latest runs: their outcome, what started them, the person behind them, the device and how long they took. Click a run to see each step: whether a condition was true or false and which branch ran, which step failed and why. A result too long to be kept whole is reported as well: the steps after it get only a part of it, or nothing.

![The run log of an automation](images/automation-runs.png)

## Who an automation acts as

A run started by a person (manually, with **Run now**, or by a change they made) acts with that person's rights: it cannot change a page they cannot change. The page history shows its changes as made by the automation, triggered by that person.

The person who creates or last edits an automation is its author: the runs nobody starts act with their rights.

An automation only changes pages of its own workspace.

## Limits

- A workspace holds at most 500 automations.
- An automation does not start itself again through its own changes, and automations that start one another stop after a few levels.
- An automation that runs too often is refused, then suspended: more than 60 times in a minute or 1,000 times in a day, unless the server is set otherwise. **Date reached** is the exception: when many dates are reached at once, the runs above these limits wait, the oldest dates first, and start over the next minutes or days. A button's clicks are counted for each person on their own, so one person clicking it a lot is not refused for the others and does not suspend it.
- A run that lasts too long is stopped.
- Runs are kept for 90 days.
- An AI agent needs AI to be set up on the server, with a key the person the automation acts as may use; it does not run on a device without a network.
- A date reached more than two days ago does not start an automation, unless it waits because of the limits above. A waiting date no longer starts it if the date is changed, if the page goes to the trash, or if the automation is paused or changed meanwhile.
- On a device without a network, the steps that change an existing page wait for the server: its content (**Insert content**, **Check tasks**), its properties or a database row's values (**Set properties**), its tags (**Add or remove tags**) and its place (**Move a page**). So do steps that need a page the device does not know yet. Creating a page runs on the device.
- An automation changed since the device last saw it does not continue on the server: the run stops at the reconnection.
- A run whose steps on the device do not match the automation is not continued on the server, nor one that gives as the page it created a page created by someone else, nor one that started before the automation's last change. Values made on the device are never used in the address or the headers of **Call a webhook**.
