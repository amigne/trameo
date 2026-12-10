# Automations: catalogs for developers

An automation is data: a trigger, then steps (actions and `if` branches), checked against three catalogs: **triggers**, **conditions** and **actions**. Adding a trigger, a condition or an action means adding an entry to a catalog; the engine, the storage and the API do not change. Design choices are in [ADR 0038](adr/0038-automations.md).

Trameo's own entries are in `server/src/trameo/automations/catalog.py`. Extension modules will add theirs through the module API (#226); their ids then start with `x.`.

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
