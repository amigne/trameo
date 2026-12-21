# ADR 0044 — Automations: definitions, catalogs and runs

- **Status**: accepted (engine, triggers, actions, editor and offline runs: #246 to #251, #214, #215 and #97, released in 0.2.0)
- **Date**: 2026-12-10
- Implements [amigne/trameo#9](https://github.com/amigne/trameo/issues/9). Uses the notifications of [ADR 0043](0043-notifications.md) and the history of [ADR 0035](0035-page-history.md).

## Context

Automations are the main goal of v0.2.0: when something happens in a workspace (a trigger), check conditions and run actions. The scoping (#9) fixed what they must do: open catalogs that modules can extend (#226), a trigger plus a tree of steps with branches and error handlers, the rights of the person behind a run or else of the author, guards against loops, excess and failures, a run log, switches. Some actions can run on a device without a network and some need the server; a run must be able to start on a device and finish on the server (#246). This ADR fixes the engine all of these rely on.

## Decision

### A module of its own

- A **`automations` module** owns the definitions, the catalogs, the runs and the guards. Like the notifications, it imports no other business module: it reaches pages, rights and notifications through interfaces given by the composition root (`Pages`, `Rights`, and the `Notifier` of `trameo.core.notify`).

### Definitions

- An **automation** belongs to a workspace: a name, a **trigger** (`{type, config}`), a list of **steps**, an **offline mode** (`online` or `partial`, used by #246), its **author**, and a state: `active`, `paused` (by a manager) or `suspended` (by a guard, with the reason).
- A **step** has an id, unique in the automation, and is one of:
  - an **action**: `{id, type: "action", action, config, catch?}`; `catch` is a list of steps run when the action fails after its retries;
  - a **branch**: `{id, type: "if", condition, then, else}`.
- A **condition** is `{type, config}` from the condition catalog, or the combinations `{all: [...]}`, `{any: [...]}`, `{not: …}`. A filter on the trigger is a branch at the start whose `else` is empty.
- **Variables**: text settings may hold `{{…}}` paths, replaced when the step runs: `{{trigger.…}}` (what the trigger gives), `{{steps.<id>.…}}` (outputs of an earlier step), `{{error.message}}` in a `catch`, and the template variables of ADR 0026 (`{{date}}`, `{{time}}`). A setting that is only one variable keeps the value's type. Unknown variables are left as written, as in templates.
- Definitions are rows in PostgreSQL, checked against the catalogs when saved (unknown type, missing or invalid setting, duplicate step id, depth of nested steps above 10: refused). They are **not** Yjs documents: one person edits them at a time, and they need checks a CRDT merge cannot give.
- **Devices** read the definitions of their workspaces through the API and keep them for offline runs (#246). **Secret settings** (an outgoing webhook's token…) are declared as such by the catalog, stored encrypted with `TRAMEO_SECRETS_KEY` (ADR 0032), never sent back: a definition read through the API shows `{"secret": true}` in their place, and a save that sends this value keeps the stored secret.
- Only the workspace's **owners** (role `manage`) list, create, edit, pause, delete and run automations, and read their runs. A dedicated permission comes later (#211).

### Catalogs

- Three registries: **triggers**, **conditions**, **actions**. Each entry declares an id (dotted, `x.` for external modules, as their slash commands), an English label and description, its **settings** (a small schema: type, required, secret, choices), its **outputs** (names the next steps can use), and **where it runs**: `local` (a device can run it alone), `server`, or `both`.
- The server-side function of an entry receives a **context**: the run (ids, depth, workspace), the acting account, the resolved settings, and the interfaces it may use. Client-side functions are registered the same way in the web app (#246).
- The registries are what #226 will expose to modules. In this version the engine ships the **manual** trigger ("Run now"), the conditions **compare** (two values and an operator: equals, differs, contains, is empty, greater, less) and the combinations, and one action: **notify** (a notification of ADR 0043 to members of the workspace, `automations.notify`). Other triggers and actions are added by #247 to #249, #214, #215 and #97.

### Runs

- A **run** is a row: automation, workspace, trigger and its data, the person behind it (if any) and the account it acts for, the device (runs started offline), the **depth** and parent run, a state (`queued`, `running`, `waiting`, `succeeded`, `failed`, `stopped`, `refused`), a **cursor** and the **variables**, a **log** (one entry per condition and action: step, result, start, duration, error, attempt), dates.
- The cursor (path of the next step in the tree, and the stack of the branches and handlers entered) and the variables make a run **resumable**: a run waits between retries without holding a worker, and a run started on a device in partial mode (#246) is handed to the server with its cursor and variables, which continues it.
- The device's word is not taken (#359): before continuing such a run, the server walks the definition again from the start, evaluating the conditions itself (the comparisons a device evaluates, at the run's start time), taking the outputs the device sent for the steps it may run, and stopping at the first step the device could not run. A cursor that does not end at that same place is refused (`device_cursor`); outputs of other steps are dropped. The names of the steps whose outputs came from the device are kept in the variables (`device_steps`), and settings that say where a request goes or what credentials it carries (`Setting.device_values = False`: the URL and headers of **Call a webhook**) are resolved without them. Only the outputs a device gives are taken (#374): those of `core.create_page` (`page_id`, `title`), none for the other device actions (`DEVICE_OUTPUTS`, the actions of `device-actions.ts`). The `page_id` must be a page id; a page the server already knows must be in the automation's workspace and created by the person who clicked, according to the author of the sync update that added it (`DocStore.creators`). A page not known yet is taken: the device sends its runs without waiting for its pages to reach the server.
- The start time of such a run is the device's (#375). It is capped at the server's present, and may not be before the definition it ran: a run that says it started more than ten minutes (`DEVICE_CLOCK_SKEW`, a device clock running late) before the automation's last change is refused (`device_time`); within that margin it is dated from the change. This time evaluates the conditions again and dates the run. No maximum age: a device may stay offline for long.
- The server runs steps in the **API process**, by a runner started with it (as the imports, ADR 0010): page changes go through the sync hub, which lives there, so that connected devices see them at once. Starting a run writes it `queued` and wakes the runner; the runner takes due runs with a lease (`FOR UPDATE SKIP LOCKED`), runs steps until the end, a wait or the time limit, and saves the cursor after each step. It also looks every 15 seconds for runs whose wait has ended and for runs whose lease expired (a restart), which it takes over. The worker only purges the old runs.
- **Error handlers**: when an action fails after its retries, the `catch` of that step runs with `{{error.message}}`, then the run goes on after the step. Without a `catch`, the run stops at that step as `failed`; steps already done stay done (they can be undone by hand).

### Rights and history

- **With a person behind the run** (button, page change): the run acts with that person's rights. **Without** (schedule, date, incoming webhook): with the author's. The acting account is fixed when the run starts.
- Each action checks the acting account's rights at the moment it acts, through the `Rights` interface (the role on the workspace, the page readable or writable). A refusal is a failure of the step, without retries.
- **The author leaves the workspace or loses the `manage` role**: their automations are suspended (`author_left`) and the owners are notified; an owner **reassigns** the automation (the new author is the one who reassigns), which makes it active again.
- **History**: pages changed by a run are written with the acting account as author and the automation's id in a new column of `doc_updates`, `automation_id`. Versions group by author and automation, and the history shows "Automation X, triggered by Y" (Y: the acting account). The change stays an ordinary change: it can be undone like any other.
- The principal the server writes with carries the automation and the depth, so that the page triggers (#247) can see that a change came from a run.

### Guards

The numbers are instance settings (`TRAMEO_AUTOMATION_*`); the values given are the defaults.

- **Loops**: a change made by a run never triggers the same automation. A run started by a change of another run has its depth plus one; above **5**, the run is `stopped` and the owners are notified.
- **Rate**: at most **60 runs per minute** and **1000 per day** per automation. A run over the limit is `refused` (an incoming webhook answers HTTP 429). After **10** refused runs in an hour, the automation is suspended (`rate`).
- **Retries**: a server action that fails with a temporary error is retried **3 times**, after 10 s, 1 min and 5 min; a permanent error (invalid settings, right refused) is not retried.
- **Failures**: a failed run (not handled by a `catch`) sends `automations.failed` to the author (severity high). After **5 failed runs in a row**, the automation is suspended (`failures`) and `automations.suspended` goes to the author and the owners.
- **Time**: a run spends at most **5 minutes** running steps (waits for retries excluded); over that it is `stopped`. AI agents (#97) will have their own limits.
- **Run log**: kept **90 days**, readable by the workspace's owners.
- **Switches**: pause per automation (managers); an instance administrator **holds** all automations of a workspace, or of the instance. A held automation does not start runs (`refused`, reason `held`); runs already started end.

### API

- `GET /api/v1/automations/catalog`: the triggers, conditions and actions with their settings.
- `GET`/`POST /api/v1/workspaces/{id}/automations`, `GET`/`PUT`/`DELETE /api/v1/automations/{id}`, `POST /api/v1/automations/{id}/pause`, `/resume`, `/reassign`, `/run` (manual trigger), `GET /api/v1/automations/{id}/runs` and `/runs/{run_id}`.
- `GET`/`PUT /api/v1/admin/automations/holds`: the instance administrator's switches.
- The editor and the run log in the interface come with #251; the history shows the automation's name now.

## Consequences

- Every trigger and action added later is an entry in a catalog: no change to the engine, to the storage or to the API.
- A run can stop and resume anywhere, which the retries, the time limit and the offline runs all need.
- `doc_updates` gains a nullable column; the history and the journal (ADR 0036) tell people's changes from those made for them by an automation.
- Runs share the API process with the requests: a slow action waits without blocking it (everything is asynchronous), and the time limit bounds a run.

## Rejected options

- **Definitions in the Yjs documents of the workspace**: offline editing for free, but merges could produce a definition that does not pass the checks, and secrets would reach every device.
- **Code written by the user (scripts)**: harder to check, to explain in a log and to run safely; the catalogs cover the needs, and modules (#226) bring the rest.
- **Running a whole run in one go, retries included**: the runner would wait minutes for a retry, and a restart would lose the run.
- **Running in the worker**: the worker has no sync hub; its page changes would not reach connected devices, nor the documents the API holds in memory.
- **Acting always with the author's rights**: a button would let anyone do what only its author can.
