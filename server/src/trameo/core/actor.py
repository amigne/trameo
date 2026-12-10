"""Who the server writes for when an automation acts (ADR 0038).

A shared type, so that the sync hub (history attribution) and the page triggers can tell
a run's changes from people's, without importing the automations module.
"""

from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True, slots=True)
class Acting:
    """An automation's run acting for an account: its changes are the account's, made
    through the automation (`doc_updates.automation_id`)."""

    user_id: UUID
    automation_id: UUID
    run_id: UUID
    depth: int = 0
