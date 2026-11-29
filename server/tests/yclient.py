"""Client Yjs minimal (pycrdt) qui parle le protocole multiplexé de `/sync`, pour les tests."""

import asyncio
from collections.abc import Callable
from types import TracebackType
from typing import Self

from pycrdt import Doc, Text, TransactionEvent
from websockets.asyncio.client import ClientConnection, connect

from trameo.sync.protocol import (
    MessageType,
    Reader,
    SyncFrame,
    SyncStep,
    decode_frame,
    encode_sync,
)


class YClient:
    """Un appareil : un document local, synchronisé avec le serveur quand il est connecté."""

    def __init__(
        self,
        url: str,
        doc_id: str,
        doc: Doc | None = None,
        *,
        headers: dict[str, str] | None = None,
        wait: bool = True,
    ) -> None:
        self.url = url
        self.doc_id = doc_id
        self.doc: Doc = doc or Doc()
        self.headers = headers or {}
        self.wait = wait
        self.ws: ClientConnection | None = None
        self.synced = asyncio.Event()
        # Raisons des refus reçus (`read`, `write`).
        self.denied: list[str] = []
        self._reader: asyncio.Task[None] | None = None
        self._applying_remote = False
        self._sub = self.doc.observe(self._on_local_change)

    @property
    def text(self) -> Text:
        return self.doc.get("content", type=Text)

    def _on_local_change(self, event: TransactionEvent) -> None:
        if self._applying_remote or self.ws is None:
            return
        update = event.update
        asyncio.get_running_loop().create_task(
            self.ws.send(encode_sync(self.doc_id, SyncStep.UPDATE, update))
        )

    async def connect(self) -> None:
        self.synced.clear()
        self.ws = await connect(self.url, additional_headers=self.headers)
        self._reader = asyncio.create_task(self._read())
        await self.ws.send(encode_sync(self.doc_id, SyncStep.STEP1, self.doc.get_state()))
        if self.wait:
            await asyncio.wait_for(self.synced.wait(), timeout=10)

    async def _read(self) -> None:
        assert self.ws is not None
        async for raw in self.ws:
            assert isinstance(raw, bytes)
            header = Reader(raw)
            header.var_string()
            if header.var_uint() == MessageType.AUTH:
                header.var_uint()
                self.denied.append(header.var_string())
                continue
            frame = decode_frame(raw)
            if not isinstance(frame, SyncFrame):
                continue
            match frame.step:
                case SyncStep.STEP1:
                    # Le serveur demande ce qui lui manque : on envoie notre différence.
                    missing = self.doc.get_update(frame.payload)
                    await self.ws.send(encode_sync(self.doc_id, SyncStep.STEP2, missing))
                    self.synced.set()
                case SyncStep.STEP2 | SyncStep.UPDATE:
                    self._applying_remote = True
                    try:
                        self.doc.apply_update(frame.payload)
                    finally:
                        self._applying_remote = False

    async def disconnect(self) -> None:
        if self.ws is not None:
            ws, self.ws = self.ws, None
            await ws.close()
        if self._reader is not None:
            await asyncio.gather(self._reader, return_exceptions=True)

    async def __aenter__(self) -> Self:
        await self.connect()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.disconnect()


async def eventually(predicate: Callable[[], bool], within: float = 5.0) -> None:
    """Attend qu'une condition devienne vraie (propagation asynchrone)."""
    async with asyncio.timeout(within):
        while not predicate():  # noqa: ASYNC110 - scrutation volontaire dans les tests
            await asyncio.sleep(0.02)
