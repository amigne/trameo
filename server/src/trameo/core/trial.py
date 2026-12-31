"""Large Yjs updates, first read in a process of their own.

Items are placed among those already there. An update that brings many of them to a large
document is first read apart, which tells how long it takes.
"""

import logging
import struct
import subprocess
import sys
from collections.abc import Sequence
from threading import Semaphore

logger = logging.getLogger(__name__)

# Steps an update takes without being tried.
FREE_STEPS = 4_000_000
# What is moved in one step when an item is cut in two: bytes of a text, or of a list.
_BYTES_MOVED = 500
_VALUES_MOVED = 5
# Seconds of processor for a whole document, for the last update alone, and for each
# megabyte more.
_WHOLE = 3.0
_ALONE = 1.0
_PER_MEGABYTE = 0.25
# What an update adds to a document that is already long to read, at most.
_LITTLE = 0.05

_SCRIPT = """
import struct, sys, time
from pycrdt import Doc
data, at, parts = sys.stdin.buffer.read(), 0, []
while at < len(data):
    size = struct.unpack_from("<Q", data, at)[0]
    parts.append(data[at + 8:at + 8 + size])
    at += 8 + size
doc, times = Doc(), [time.process_time()]
for number, part in enumerate(parts):
    try:
        doc.apply_update(part)
    except BaseException:
        pass
    if number >= len(parts) - 2:
        times.append(time.process_time())
print(times[-1] - times[0], times[-1] - times[-2], flush=True)
"""

# Two at a time: the others wait in their threads.
_turn = Semaphore(2)


def steps_of(loose: int, items: int, cuts: int, size: int, values: int) -> int:
    """The most steps an update takes: each loose item may go past all the items, and each
    of them and of the ranges deleted may cut one that holds most of the document."""
    moved = size // _BYTES_MOVED + values // _VALUES_MOVED
    return loose * items + (loose + cuts) * moved


def affordable(parts: Sequence[bytes]) -> bool:
    """Whether a document made of these updates, the last one being new, is read in a
    reasonable time. To run in a thread: it may take some seconds."""
    size = sum(map(len, parts)) / 1_000_000
    whole = _WHOLE + _PER_MEGABYTE * size
    alone = _ALONE + _PER_MEGABYTE * len(parts[-1]) / 1_000_000
    data = b"".join(piece for part in parts for piece in (struct.pack("<Q", len(part)), part))
    with _turn:
        try:
            done = subprocess.run(  # noqa: S603
                [sys.executable, "-I", "-c", _SCRIPT],
                input=data,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=3 * whole + 5,
                check=True,
            )
        except subprocess.TimeoutExpired, subprocess.CalledProcessError:
            return False
        except OSError:
            logger.exception("an update could not be tried")
            return False
    total, last = map(float, done.stdout.split())
    return last <= alone and (total <= whole or last <= _LITTLE)


__all__ = ["FREE_STEPS", "affordable", "steps_of"]
