import asyncio

import httpx
import pytest
from pydantic import SecretStr

from engine.riot.client import RiotClient
from engine.riot.errors import InvalidApiKey, NotFound, RiotError

KEY = "RGAPI-super-secret-test-key-1234"


class CountingLimiter:
    def __init__(self) -> None:
        self.calls = 0

    async def acquire(self) -> None:
        self.calls += 1


class Harness:
    def __init__(self, handler) -> None:
        self.requests: list[httpx.Request] = []
        self.sleeps: list[float] = []
        self.limiter = CountingLimiter()

        def wrapped(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return handler(request)

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(wrapped))

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)

    def client(self, **kwargs) -> RiotClient:
        return RiotClient(
            SecretStr(KEY),
            http=self.http,
            limiter=self.limiter,
            sleep=self.sleep,
            **kwargs,
        )


def run(coro):
    return asyncio.run(coro)


def test_match_ids_builds_the_right_request():
    h = Harness(lambda r: httpx.Response(200, json=["NA1_1", "NA1_2"]))

    async def go():
        async with h.client() as c:
            return await c.match_ids("abc/def", start_time=1700000000, count=50, start=100)

    assert run(go()) == ["NA1_1", "NA1_2"]
    request = h.requests[0]
    assert request.url.host == "americas.api.riotgames.com"
    assert request.url.raw_path.split(b"?")[0] == b"/lol/match/v5/matches/by-puuid/abc%2Fdef/ids"
    assert dict(request.url.params) == {
        "queue": "420",
        "type": "ranked",
        "start": "100",
        "count": "50",
        "startTime": "1700000000",
    }
    assert request.headers["X-Riot-Token"] == KEY


def test_match_ids_omits_start_time_when_not_given():
    h = Harness(lambda r: httpx.Response(200, json=[]))

    async def go():
        async with h.client() as c:
            await c.match_ids("p")

    run(go())
    assert "startTime" not in h.requests[0].url.params


def test_match_uses_the_regional_host():
    h = Harness(lambda r: httpx.Response(200, json={"metadata": {"matchId": "NA1_9"}}))

    async def go():
        async with h.client() as c:
            return await c.match("NA1_9")

    assert run(go()) == {"metadata": {"matchId": "NA1_9"}}
    assert h.requests[0].url.host == "americas.api.riotgames.com"
    assert h.requests[0].url.path == "/lol/match/v5/matches/NA1_9"


def test_league_entries_uses_the_platform_host_and_page():
    h = Harness(lambda r: httpx.Response(200, json=[{"puuid": "x"}]))

    async def go():
        async with h.client() as c:
            return await c.league_entries("emerald", "i", page=3)

    assert run(go()) == [{"puuid": "x"}]
    request = h.requests[0]
    assert request.url.host == "na1.api.riotgames.com"
    assert request.url.path == "/lol/league/v4/entries/RANKED_SOLO_5x5/EMERALD/I"
    assert request.url.params["page"] == "3"


def test_apex_league_returns_the_entries_list():
    h = Harness(lambda r: httpx.Response(200, json={"tier": "CHALLENGER", "entries": [{"a": 1}]}))

    async def go():
        async with h.client() as c:
            return await c.apex_league("Challenger")

    assert run(go()) == [{"a": 1}]
    assert h.requests[0].url.path == "/lol/league/v4/challengerleagues/by-queue/RANKED_SOLO_5x5"


def test_apex_league_rejects_other_tiers():
    h = Harness(lambda r: httpx.Response(200, json={}))

    async def go():
        async with h.client() as c:
            await c.apex_league("emerald")

    with pytest.raises(ValueError):
        run(go())
    assert h.requests == []


def test_429_waits_for_retry_after_then_succeeds():
    responses = iter(
        [httpx.Response(429, headers={"Retry-After": "7"}), httpx.Response(200, json=[])]
    )
    h = Harness(lambda r: next(responses))

    async def go():
        async with h.client() as c:
            return await c.match_ids("p")

    assert run(go()) == []
    assert h.sleeps == [7.0]
    assert len(h.requests) == 2
    assert h.limiter.calls == 2  # every attempt goes through the limiter


def test_429_without_retry_after_waits_one_second():
    responses = iter([httpx.Response(429), httpx.Response(200, json=[])])
    h = Harness(lambda r: next(responses))

    async def go():
        async with h.client() as c:
            await c.match_ids("p")

    run(go())
    assert h.sleeps == [1.0]


def test_5xx_backs_off_exponentially_then_succeeds():
    responses = iter([httpx.Response(503), httpx.Response(500), httpx.Response(200, json=[])])
    h = Harness(lambda r: next(responses))

    async def go():
        async with h.client() as c:
            return await c.match_ids("p")

    assert run(go()) == []
    assert h.sleeps == [1.0, 2.0]


def test_gives_up_after_max_retries():
    h = Harness(lambda r: httpx.Response(503))

    async def go():
        async with h.client(max_retries=2) as c:
            await c.match_ids("p")

    with pytest.raises(RiotError, match="503"):
        run(go())
    assert len(h.requests) == 3
    assert h.sleeps == [1.0, 2.0]


def test_repeated_429_eventually_raises():
    h = Harness(lambda r: httpx.Response(429, headers={"Retry-After": "1"}))

    async def go():
        async with h.client(max_retries=1) as c:
            await c.match_ids("p")

    with pytest.raises(RiotError, match="429"):
        run(go())


def test_network_errors_are_retried():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.ConnectError("boom", request=request)
        return httpx.Response(200, json=[])

    h = Harness(handler)

    async def go():
        async with h.client() as c:
            return await c.match_ids("p")

    assert run(go()) == []
    assert h.sleeps == [1.0]


def test_persistent_network_errors_raise_riot_error():
    def handler(request):
        raise httpx.ConnectError("boom", request=request)

    h = Harness(handler)

    async def go():
        async with h.client(max_retries=1) as c:
            await c.match_ids("p")

    with pytest.raises(RiotError, match="Network error"):
        run(go())


def test_404_raises_not_found_without_retrying():
    h = Harness(lambda r: httpx.Response(404))

    async def go():
        async with h.client() as c:
            await c.match("NA1_missing")

    with pytest.raises(NotFound):
        run(go())
    assert len(h.requests) == 1
    assert h.sleeps == []


@pytest.mark.parametrize("status", [401, 403])
def test_auth_errors_raise_invalid_api_key_with_a_friendly_message(status):
    h = Harness(lambda r: httpx.Response(status))

    async def go():
        async with h.client() as c:
            await c.match("NA1_1")

    with pytest.raises(InvalidApiKey, match="24 hours") as info:
        run(go())
    assert len(h.requests) == 1
    assert KEY not in str(info.value)
    assert KEY not in repr(info.value)


def test_other_statuses_raise_riot_error():
    h = Harness(lambda r: httpx.Response(400))

    async def go():
        async with h.client() as c:
            await c.match("NA1_1")

    with pytest.raises(RiotError, match="400"):
        run(go())


def test_the_key_never_appears_in_repr_str_errors_or_urls():
    h = Harness(lambda r: httpx.Response(503))
    client = h.client(max_retries=1)
    assert KEY not in repr(client)
    assert KEY not in str(client)

    async def go():
        async with client as c:
            await c.match_ids("p")

    with pytest.raises(RiotError) as info:
        run(go())
    assert KEY not in str(info.value)
    assert KEY not in repr(info.value)
    for request in h.requests:
        assert KEY not in str(request.url)
        assert request.headers["X-Riot-Token"] == KEY


def test_network_error_message_never_contains_the_key():
    def handler(request):
        raise httpx.ConnectError(f"failed with {KEY}", request=request)

    h = Harness(handler)

    async def go():
        async with h.client(max_retries=0) as c:
            await c.match_ids("p")

    with pytest.raises(RiotError) as info:
        run(go())
    assert KEY not in str(info.value)
    assert info.value.__cause__ is None
    assert info.value.__suppress_context__


def test_default_client_owns_and_closes_its_http_client():
    async def go():
        async with RiotClient(SecretStr(KEY)) as c:
            inner = c._http
            assert not inner.is_closed
        assert inner.is_closed

    run(go())


def test_injected_http_client_is_not_closed():
    h = Harness(lambda r: httpx.Response(200, json=[]))

    async def go():
        async with h.client():
            pass
        assert not h.http.is_closed
        await h.http.aclose()

    run(go())
