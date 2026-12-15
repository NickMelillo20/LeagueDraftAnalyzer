"""Async client for the Riot API.

What it handles for the caller:
- Rate limiting (every request first waits for the limiter).
- Retries: 429 waits for Retry-After; 5xx and network errors back off exponentially.
- Errors: 404 -> NotFound, 401/403 -> InvalidApiKey, anything else -> RiotError.

The API key is only ever sent in the X-Riot-Token header. It is not in URLs, not in
repr(), and not in error messages.
"""

import asyncio
from collections.abc import Awaitable, Callable
from types import TracebackType
from typing import Any, Self
from urllib.parse import quote

import httpx
from pydantic import SecretStr

from engine.riot.errors import InvalidApiKey, NotFound, RiotError
from engine.riot.limiter import RateLimiter

RANKED_SOLO_QUEUE_ID = 420
RANKED_SOLO_QUEUE = "RANKED_SOLO_5x5"
APEX_TIERS = ("master", "grandmaster", "challenger")


class RiotClient:
    def __init__(
        self,
        api_key: SecretStr,
        platform: str = "na1",
        region: str = "americas",
        *,
        http: httpx.AsyncClient | None = None,
        limiter: RateLimiter | None = None,
        max_retries: int = 4,
        backoff_base: float = 1.0,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._api_key = api_key
        # League endpoints live on the platform host (na1), match endpoints on the
        # regional host (americas).
        self._platform_url = f"https://{platform}.api.riotgames.com"
        self._region_url = f"https://{region}.api.riotgames.com"
        self._platform = platform
        self._region = region
        self._owns_http = http is None
        self._http = http if http is not None else httpx.AsyncClient(timeout=15.0)
        self._limiter = limiter if limiter is not None else RateLimiter()
        self._max_retries = max_retries
        self._backoff_base = backoff_base
        self._sleep = sleep

    def __repr__(self) -> str:
        return f"RiotClient(platform={self._platform!r}, region={self._region!r})"

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    # ---- Endpoints ---------------------------------------------------------

    async def league_entries(self, tier: str, division: str, page: int = 1) -> list[dict[str, Any]]:
        """Players of one ranked solo tier and division, e.g. ("EMERALD", "I"). 205 per page."""
        path = (
            f"/lol/league/v4/entries/{RANKED_SOLO_QUEUE}"
            f"/{quote(tier.upper(), safe='')}/{quote(division.upper(), safe='')}"
        )
        return await self._get(self._platform_url, path, {"page": page})

    async def apex_league(self, tier: str) -> list[dict[str, Any]]:
        """Entries of the master, grandmaster or challenger ladder."""
        tier = tier.lower()
        if tier not in APEX_TIERS:
            raise ValueError(f"tier must be one of {APEX_TIERS}, got {tier!r}")
        # Current league-v4 route. (The old /{tier}league?queue= route no longer exists, and
        # Riot answers unknown routes with 403, which looks like a bad API key.)
        data = await self._get(
            self._platform_url, f"/lol/league/v4/{tier}leagues/by-queue/{RANKED_SOLO_QUEUE}"
        )
        return data["entries"]

    async def match_ids(
        self,
        puuid: str,
        *,
        start_time: int | None = None,
        count: int = 100,
        start: int = 0,
    ) -> list[str]:
        """Ranked solo match ids of one player, newest first. start_time is epoch seconds."""
        params: dict[str, Any] = {
            "queue": RANKED_SOLO_QUEUE_ID,
            "type": "ranked",
            "start": start,
            "count": count,
        }
        if start_time is not None:
            params["startTime"] = start_time
        path = f"/lol/match/v5/matches/by-puuid/{quote(puuid, safe='')}/ids"
        return await self._get(self._region_url, path, params)

    async def match(self, match_id: str) -> dict[str, Any]:
        """The raw match-v5 payload."""
        return await self._get(
            self._region_url, f"/lol/match/v5/matches/{quote(match_id, safe='')}"
        )

    # ---- Request machinery ----------------------------------------------------

    async def _get(self, base: str, path: str, params: dict[str, Any] | None = None) -> Any:
        url = base + path
        headers = {"X-Riot-Token": self._api_key.get_secret_value()}
        for attempt in range(self._max_retries + 1):
            last = attempt == self._max_retries
            await self._limiter.acquire()
            try:
                response = await self._http.get(url, params=params, headers=headers)
            except httpx.TransportError as exc:
                if last:
                    raise RiotError(f"Network error calling Riot ({type(exc).__name__})") from None
                await self._sleep(self._backoff_base * 2**attempt)
                continue

            status = response.status_code
            if status == 200:
                return response.json()
            if status == 429:
                if last:
                    raise RiotError(f"Rate limited by Riot (HTTP 429) on {path}")
                await self._sleep(_retry_after(response))
                continue
            if status >= 500:
                if last:
                    raise RiotError(f"Riot server error (HTTP {status}) on {path}")
                await self._sleep(self._backoff_base * 2**attempt)
                continue
            if status == 404:
                raise NotFound(f"Not found: {path}")
            if status in (401, 403):
                raise InvalidApiKey(
                    f"Riot rejected the API key (HTTP {status}). Development keys expire "
                    "every 24 hours: create a new one at developer.riotgames.com and put it "
                    "in RIOT_API_KEY in your .env file."
                )
            raise RiotError(f"Unexpected Riot response (HTTP {status}) on {path}")
        raise RiotError(f"Riot request failed: {path}")  # pragma: no cover


def _retry_after(response: httpx.Response) -> float:
    try:
        return max(0.0, float(response.headers.get("Retry-After", "1")))
    except ValueError:
        return 1.0
