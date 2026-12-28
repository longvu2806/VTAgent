"""Failed sign-ins: too many for one key (an email, or a client address) lock that key for a while, so passwords
cannot be guessed at speed. Kept in memory: the API runs as one process, and a restart forgets the locks."""

from __future__ import annotations

import math
import threading
import time
from collections.abc import Callable


class SignInThrottle:
    def __init__(self, lock_s: float, clock: Callable[[], float] = time.monotonic):
        self.lock_s = lock_s
        self.clock = clock
        self._failures: dict[str, list[float]] = {}  # key -> times of its recent failures
        self._locked_until: dict[str, float] = {}
        self._mutex = threading.Lock()

    def wait_s(self, *keys: str) -> int:
        """Seconds until all ``keys`` may try again; 0 when none is locked."""
        now = self.clock()
        with self._mutex:
            return max((math.ceil(until - now) for k in keys if (until := self._locked_until.get(k, 0)) > now), default=0)

    def failed(self, limits: dict[str, int]) -> None:
        """A failed sign-in, counted for each key; a key that reaches its limit within the lock time is locked."""
        now = self.clock()
        with self._mutex:
            for key, limit in limits.items():
                recent = [t for t in self._failures.get(key, []) if now - t < self.lock_s] + [now]
                if len(recent) >= limit:
                    self._locked_until[key] = now + self.lock_s
                    recent = []
                self._failures[key] = recent

    def succeeded(self, key: str) -> None:
        with self._mutex:
            self._failures.pop(key, None)
