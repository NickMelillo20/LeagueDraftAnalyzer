import asyncio

import pytest

from engine.riot.limiter import RateLimiter


class FakeTime:
    """A clock that only moves when someone sleeps, so tests run instantly."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def make(limits, fake: FakeTime, headroom: float = 0.0) -> RateLimiter:
    return RateLimiter(limits, headroom=headroom, clock=fake.clock, sleep=fake.sleep)


def test_requests_under_the_limit_do_not_wait():
    fake = FakeTime()
    limiter = make([(3, 1.0)], fake)

    async def run():
        for _ in range(3):
            await limiter.acquire()

    asyncio.run(run())
    assert fake.sleeps == []


def test_waits_until_the_oldest_request_leaves_the_window():
    fake = FakeTime()
    limiter = make([(2, 1.0)], fake)
    start = fake.now

    async def run():
        for _ in range(3):
            await limiter.acquire()

    asyncio.run(run())
    # The third request had to wait one full second for the first to expire.
    assert fake.sleeps == [pytest.approx(1.0)]
    assert fake.now == pytest.approx(start + 1.0)


def test_slowest_window_wins():
    fake = FakeTime()
    limiter = make([(10, 1.0), (3, 60.0)], fake)

    async def run():
        for _ in range(4):
            await limiter.acquire()

    asyncio.run(run())
    # 10/s is never hit, but the 4th request must wait out the 3-per-minute window.
    assert sum(fake.sleeps) == pytest.approx(60.0)


def test_headroom_lowers_the_effective_limit():
    fake = FakeTime()
    limiter = make([(20, 1.0)], fake, headroom=0.05)  # 19 per second

    async def run():
        for _ in range(19):
            await limiter.acquire()
        assert fake.sleeps == []
        await limiter.acquire()

    asyncio.run(run())
    assert len(fake.sleeps) == 1


def test_window_slides_instead_of_resetting():
    fake = FakeTime()
    limiter = make([(2, 10.0)], fake)

    async def run():
        await limiter.acquire()  # t=0
        fake.now += 6
        await limiter.acquire()  # t=6
        await limiter.acquire()  # must wait until t=10, when the first expires

    asyncio.run(run())
    assert fake.sleeps == [pytest.approx(4.0)]


def test_concurrent_callers_are_all_served_within_the_limit():
    fake = FakeTime()
    limiter = make([(2, 1.0)], fake)
    stamps: list[float] = []

    async def worker():
        await limiter.acquire()
        stamps.append(fake.now)

    async def run():
        await asyncio.gather(*(worker() for _ in range(6)))

    asyncio.run(run())
    assert len(stamps) == 6
    # Never more than 2 requests inside any 1 second window.
    for t in stamps:
        assert sum(1 for s in stamps if t <= s < t + 1.0) <= 2


def test_invalid_arguments():
    with pytest.raises(ValueError):
        RateLimiter([])
    with pytest.raises(ValueError):
        RateLimiter([(1, 1.0)], headroom=1.0)


def test_production_limits_are_looser_than_development():
    from engine.riot.limiter import DEFAULT_LIMITS, PRODUCTION_LIMITS

    assert PRODUCTION_LIMITS[0][0] > DEFAULT_LIMITS[0][0]
    assert (
        PRODUCTION_LIMITS[1][0] / PRODUCTION_LIMITS[1][1]
        > DEFAULT_LIMITS[1][0] / DEFAULT_LIMITS[1][1]
    )
