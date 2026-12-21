"""A cache that forgets the least recently used entries past a limit (#577).

The limit counts entries, or what `weight` gives for each value (bytes, rows…). A value
heavier than the limit on its own is not kept.
"""

from collections import OrderedDict
from collections.abc import Callable


class Lru[K, V]:
    def __init__(self, limit: int, weight: Callable[[V], int] = lambda _: 1) -> None:
        self.limit = limit
        self._weight = weight
        self._entries: OrderedDict[K, tuple[V, int]] = OrderedDict()
        self.total = 0

    def __len__(self) -> int:
        return len(self._entries)

    def __contains__(self, key: K) -> bool:
        return key in self._entries

    def get(self, key: K) -> V | None:
        found = self._entries.get(key)
        if found is None:
            return None
        self._entries.move_to_end(key)
        return found[0]

    def put(self, key: K, value: V) -> V:
        self.pop(key)
        weight = self._weight(value)
        if weight <= self.limit:
            self._entries[key] = (value, weight)
            self.total += weight
            while self.total > self.limit:
                _, (_, dropped) = self._entries.popitem(last=False)
                self.total -= dropped
        return value

    def pop(self, key: K) -> V | None:
        found = self._entries.pop(key, None)
        if found is None:
            return None
        self.total -= found[1]
        return found[0]

    def clear(self) -> None:
        self._entries.clear()
        self.total = 0
