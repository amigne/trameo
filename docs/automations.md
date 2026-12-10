# Automations: catalogs for developers

An automation is data: a trigger, then steps (actions and `if` branches), checked against three catalogs: **triggers**, **conditions** and **actions**. Adding a trigger, a condition or an action means adding an entry to a catalog; the engine, the storage and the API do not change. Design choices are in [ADR 0038](adr/0038-automations.md).

Trameo's own entries are in `server/src/trameo/automations/catalog.py`. Modules add theirs on both sides (see [From a module](#from-a-module)); their ids start with `x.`.

## Trameo's entries

| Kind      | Id                      | Settings                                                                                 | Outputs                                                          | Runs   |
| --------- | ----------------------- | ---------------------------------------------------------------------------------------- | ---------------------------------------------------------------- | ------ |
| Trigger   | `core.manual`           |                                                                                          |                                                                  | both   |
| Trigger   | `core.page_created`     | `folder`, `subfolders`                                                                   | `page_id`, `title`, `parent_id`, `kind`                          | both   |
| Trigger   | `core.property_changed` | `property` (name or id), `from`, `to`, `folder`                                          | `page_id`, `title`, `property_id`, `property`, `before`, `after` | both   |
| Condition | `core.compare`          | `left`, `operator` (equals, differs, contains, empty, not_empty, greater, less), `right` |                                                                  | both   |
| Action    | `core.notify`           | `to` (member ids, `author`, `trigger`), `title`, `message`, `severity`, `page`           | `sent`                                                           | server |
| Action    | `core.create_page`      | `title`, `folder`, `template`                                                            | `page_id`, `title`                                               | both   |
| Action    | `core.insert_blocks`    | `page`, `position` (end, start, heading), `heading`, `markdown` or `template`            | `page_id`, `inserted`                                            | both   |
| Action    | `core.set_properties`   | `page`, `values` (property name or id → value, `null` empties)                           | `page_id`                                                        | both   |
| Action    | `core.check_tasks`      | `page`, `checked`, `heading`                                                             | `page_id`, `changed`                                             | both   |
| Action    | `core.change_tags`      | `page`, `add`, `remove` (names, a list or comma-separated)                               | `page_id`                                                        | both   |
| Action    | `core.move_page`        | `page`, `folder` (empty: the root), `trash`                                              | `page_id`                                                        | both   |

Page triggers come from the stored updates: the sync hub records with each update the properties it changed (values before and after) and the entries it created (`doc_updates.changes`), and the run that wrote it. A dispatcher in the API process reads them from a cursor kept in `automation_cursor` (`trameo/api/page_triggers.py`); each run keeps the key of the change that started it (`automation_runs.source_key`, unique per automation), so a restart never loses or repeats a run. Values are given as people see them (option names, not ids), and `from`/`to` compare them ignoring case. A change made by a run carries it: it never starts the same automation, and chains stop at the configured depth. Templates start nothing.

Page actions take the triggering page (`{{trigger.page_id}}`) when `page` is empty, and accept only pages of the automation's workspace. A template's content is expanded as when a person uses it (ADR 0026): `{{PARENT}}`, then `{{date}}`, `{{time}}`, `{{title}}`, `{{author}}` (the account the run acts for). On the server, the actions change copies of the documents and apply their updates through the sync hub (`trameo/api/automation_actions.py`, operations in `trameo/documents/automation_ops.py`); devices will run the same operations offline (#246).

## A definition

```json
{
  "name": "Big orders",
  "trigger": { "type": "core.manual" },
  "steps": [
    {
      "id": "big",
      "type": "if",
      "condition": {
        "type": "core.compare",
        "config": { "left": "{{trigger.amount}}", "operator": "greater", "right": 1000 }
      },
      "then": [
        {
          "id": "tell",
          "type": "action",
          "action": "core.notify",
          "config": { "to": ["author"], "title": "Order of {{trigger.amount}}" },
          "catch": []
        }
      ],
      "else": []
    }
  ]
}
```

- Each step has an `id`, unique in the automation.
- A condition is `{type, config}`, or a combination: `{"all": [...]}`, `{"any": [...]}`, `{"not": {...}}`.
- `catch` holds the steps run when the action fails after its retries; `{{error.message}}` then says why. The run goes on after the step.
- Text settings may hold variables: `{{trigger.…}}`, `{{steps.<id>.<output>}}`, `{{error.message}}`, `{{date}}`, `{{time}}`. A setting that is only one variable keeps the value's type.

## An entry

```python
from trameo.automations import Action, Context, Setting, StepError


async def send_sms(context: Context, config: dict[str, Any]) -> dict[str, Any]:
    try:
        message_id = await sms_gateway.send(config["number"], config["text"], config["token"])
    except GatewayBusy as exc:
        raise StepError("The SMS gateway is busy.", temporary=True) from exc
    return {"message_id": message_id}


registry.add_action(
    Action(
        "x.sms.send",
        "Send an SMS",
        "Sends a text message.",
        settings=(
            Setting("number", "text", "Number", required=True),
            Setting("text", "text", "Text", required=True),
            Setting("token", "text", "Gateway token", required=True, secret=True),
        ),
        outputs=("message_id",),
        where="server",
        run=send_sms,
    )
)
```

- **Settings** declare their kind (`text`, `number`, `boolean`, `choice`, `members`, `page`, `any`), whether they are required, and whether they are **secret**. Secrets are stored encrypted, never sent back by the API, and given decrypted to `run` only.
- **Outputs** are the names the next steps can read as `{{steps.<id>.<name>}}`.
- **Where it runs**: `local` (a device can run it alone, without a network), `server`, or `both`. Devices use it to decide what they can run offline (#246).
- A condition is a `Condition` whose `check(context, config)` returns a boolean. A trigger is a `Trigger`; `personal=True` means a person is behind each run (a button, a page change), whose rights the run uses. Otherwise the author's rights apply.

## The context

`run` and `check` receive a `Context`:

- `run_id`, `automation_id`, `automation_name`, `workspace_id`, `author_id`;
- `acting_id`: the account the run acts for, and `triggered_by`: the person behind it, if any;
- `depth`: how many runs triggered one another before this one;
- `variables`, `now`;
- `require_page(page_id, "read" | "write")`: fails the step when the acting account may not;
- `write(doc_id, update)`: applies a Yjs update to a document. The change is stored with the acting account as author and the automation's id, and shown in the history as “Automation X, triggered by Y”;
- `notify(events)`: sends notifications (`trameo.core.notify.Event`, ADR 0037).

## Failures

Raise `StepError(message)` for a failure that will not go away (invalid settings, a right refused), `StepError(message, temporary=True)` for one worth retrying (network, a busy service). Temporary failures are retried 3 times (after 10 s, 1 min, 5 min) before the `catch` runs, or the run fails. Any other exception is a permanent failure, logged on the server.

A run spends at most 5 minutes running steps: `run` is cancelled past its share of that time.

## From a module

A module declares the same entries on both sides, with the same ids, which start with `x.`.

**On the server**, an `AutomationModule` behind an entry point of the `trameo.automations` group:

```python
from trameo.automations import Action, AutomationModule, Setting

automations = AutomationModule(
    "progress",
    "Progress bar",
    actions=(
        Action(
            "x.progress.set",
            "Set a progress bar",
            settings=(Setting("page", "page", required=True), Setting("value", "number")),
            where="both",
            run=set_progress,
        ),
    ),
)
```

```toml
[project.entry-points."trameo.automations"]
progress = "trameo_block_progress:automations"
```

**On the client**, under `automations` in the `TrameoModule`. The device runs `local` and `both` entries itself, without a network (#246), with `run` for actions and `check` for conditions:

```ts
export default defineModule({
  id: "progress",
  name: "Progress bar",
  automations: {
    actions: [
      {
        id: "x.progress.set",
        label: msg("Set a progress bar"),
        settings: [
          { name: "page", kind: "page", required: true },
          { name: "value", kind: "number" },
        ],
        where: "both",
        run: async (context, config) => ({ value: config.value }),
      },
    ],
  },
});
```

Rules, checked on both sides (`add_modules` on the server, `AutomationCatalog` on the client):

- every id of a module starts with `x.`;
- an id is declared once: a module that reuses one already declared, by Trameo or another module, is refused.

A refused module loses its automation entries only, with the reason in the server log; its blocks stay. The catalog of the API (`GET /api/v1/automations/catalog`) says which module each entry comes from (`module`, `core` for Trameo's own).
