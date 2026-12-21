"""What an action or a condition of an extension module receives (#226, ADR 0048).

The same powers as the core's `Context`, through a narrower door: the ids of the run, the
rights checks, writing a page as the acting account, notifying, and the network through
the address guard. Never the service itself, the database or the settings: so that the
server side of modules can later run in a separate process (#244) without changing.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from datetime import datetime
from types import MappingProxyType
from typing import TYPE_CHECKING, Any
from uuid import UUID

import httpx

from trameo.automations.registry import StepError
from trameo.core.config import get_settings
from trameo.core.network import AddressPolicy, client_for
from trameo.core.notify import Event

if TYPE_CHECKING:
    from trameo.automations.service import Context


class StepContext:
    """Given to a module's `Action.run` and `Condition.check` instead of `Context`."""

    __slots__ = ("_context", "log", "module_id")

    def __init__(self, context: Context, module_id: str) -> None:
        self._context = context
        self.module_id = module_id
        self.log = logging.getLogger(f"trameo.module.{module_id}")

    @property
    def run_id(self) -> UUID:
        return self._context.run_id

    @property
    def automation_id(self) -> UUID:
        return self._context.automation_id

    @property
    def workspace_id(self) -> UUID:
        return self._context.workspace_id

    @property
    def acting_id(self) -> UUID:
        """The account the run acts for."""
        return self._context.acting_id

    @property
    def triggered_by(self) -> UUID | None:
        return self._context.triggered_by

    @property
    def now(self) -> datetime:
        return self._context.now

    @property
    def variables(self) -> Mapping[str, Any]:
        return MappingProxyType(self._context.variables)

    async def require_page(self, page_id: UUID, action: str = "write") -> None:
        """A permanent failure when the acting account may not read or write the page."""
        await self._context.require_page(page_id, action, hidden=True)

    async def require_workspace(self, action: str = "write") -> None:
        await self._context.require_workspace(action)

    async def write(self, doc_id: str, update: bytes) -> None:
        """Changes a page of the automation's workspace that the acting account may write
        (#543); any other document is a permanent failure."""
        try:
            page_id = UUID(doc_id)
        except ValueError:
            page_id = None
        if page_id is None or str(page_id) != doc_id:
            raise StepError("The automation may not change this page.")
        await self._context.require_page(page_id, "write", hidden=True)
        await self._context.write(doc_id, update)

    async def notify(self, events: Sequence[Event]) -> int:
        return await self._context.notify(events)

    def http(self) -> httpx.AsyncClient:
        """An HTTP client limited to the addresses automations may reach
        (`TRAMEO_AUTOMATION_ALLOWED_NETWORKS`): never the server's own network."""
        allowed = get_settings().automation_allowed_networks.split(",")
        return client_for(AddressPolicy.restricted(a for a in allowed if a.strip()))
