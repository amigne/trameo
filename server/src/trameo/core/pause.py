"""Long computations on the event loop: they let the other requests go on now and then."""

import asyncio
import time

# Seconds of work between two pauses.
EVERY = 0.02


class Pause:
    """Awaited at each step of a loop; gives way only once enough time has passed. A
    document read across several steps may change in between."""

    def __init__(self) -> None:
        self._since = time.perf_counter()

    async def __call__(self) -> None:
        if time.perf_counter() - self._since > EVERY:
            await asyncio.sleep(0)
            self._since = time.perf_counter()
