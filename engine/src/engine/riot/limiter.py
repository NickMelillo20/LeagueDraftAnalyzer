"""Sliding-window rate limiter.

Riot allows several limits at once (a development key: 20 requests per second AND
100 per 2 minutes). A request must fit inside every window, so we remember the time
of each recent request and wait until the oldest one in the busiest window expires.

The clock and sleep function are injectable so tests can run it instantly.
"""

import asyncio
import math
import time
from collections import deque
from collections.abc import Awaitable, Callable, Sequence

# (requests, seconds) pairs for a Riot development key.
DEFAULT_LIMITS: tuple[tuple[int, float], ...] = ((20, 1.0), (100, 120.0))

# A production key allows far more (match-v5: 2000 per 10 s) but ladder pages allow 50 per
# 10 s. Staying at 40/s keeps ladder calls rare enough that the client's 429 retry copes.
PRODUCTION_LIMITS: tuple[tuple[int, float], ...] = ((40, 1.0), (1500, 10.0))


class RateLimiter:
    def __init__(
        self,
        limits: Sequence[tuple[int, float]] = DEFAULT_LIMITS,
        *,
        headroom: float = 0.05,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if not limits:
            raise ValueError("at least one limit is required")
        if not 0 <= headroom < 1:
            raise ValueError("headroom must be in [0, 1)")
        # Stay slightly under each limit so clock skew never causes a 429.
        self._windows: list[tuple[int, float, deque[float]]] = [
            (max(1, math.floor(count * (1 - headroom))), seconds, deque())
            for count, seconds in limits
        ]
        self._clock = clock
        self._sleep = sleep
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        """Wait until one more request fits in every window, then record it."""
        # The lock makes concurrent callers queue up in order.
        async with self._lock:
            while True:
                now = self._clock()
                wait = 0.0
                for limit, seconds, stamps in self._windows:
                    while stamps and stamps[0] <= now - seconds:
                        stamps.popleft()
                    if len(stamps) >= limit:
                        wait = max(wait, stamps[0] + seconds - now)
                if wait <= 0:
                    for _, _, stamps in self._windows:
                        stamps.append(now)
                    return
                await self._sleep(wait)
