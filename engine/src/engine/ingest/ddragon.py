"""Sync champion data from Data Dragon, Riot's public static-data CDN (no API key needed).

Run it (from engine/):  uv run python -m engine.ingest.ddragon

The work is split into small steps so each can be tested on its own:
  fetch (network) -> parse (pure function) -> upsert (database)

The HTTP client is passed in rather than created inside each function. Tests hand in a
client backed by httpx.MockTransport, so they never touch the real network.
"""

import logging
import sys
from collections.abc import Callable
from dataclasses import dataclass

import httpx
from pydantic import BaseModel
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from engine.db.models import Champion, Patch

DDRAGON_BASE_URL = "https://ddragon.leagueoflegends.com"
LOCALE = "en_US"

log = logging.getLogger(__name__)


# --- Shape of the raw Data Dragon payload (only the fields we use) -----------------
# Validating with Pydantic means a format change on Riot's side fails loudly here,
# with a clear message, instead of writing bad rows to the database.


class _RawImage(BaseModel):
    full: str


class _RawChampion(BaseModel):
    id: str  # slug, e.g. "MonkeyKing"
    key: str  # numeric id as a string, e.g. "62"
    name: str
    title: str
    tags: list[str]
    image: _RawImage


class _RawChampionFile(BaseModel):
    version: str
    data: dict[str, _RawChampion]


@dataclass(frozen=True)
class ChampionRecord:
    id: int
    slug: str
    name: str
    title: str
    tags: list[str]
    image_file: str


@dataclass(frozen=True)
class SyncResult:
    version: str
    champion_count: int


# --- Pure helpers ------------------------------------------------------------------


def champion_image_url(version: str, image_file: str) -> str:
    return f"{DDRAGON_BASE_URL}/cdn/{version}/img/champion/{image_file}"


def parse_champions(payload: dict) -> list[ChampionRecord]:
    """Turn Data Dragon's champion.json into records, sorted by name."""
    parsed = _RawChampionFile.model_validate(payload)
    records = [
        ChampionRecord(
            id=int(raw.key),
            slug=raw.id,
            name=raw.name,
            title=raw.title,
            tags=raw.tags,
            image_file=raw.image.full,
        )
        for raw in parsed.data.values()
    ]
    return sorted(records, key=lambda r: r.name)


# --- Network -----------------------------------------------------------------------


def fetch_latest_version(client: httpx.Client) -> str:
    response = client.get("/api/versions.json")
    response.raise_for_status()
    versions = response.json()
    if not versions:
        raise ValueError("Data Dragon returned an empty version list")
    return versions[0]  # The list is newest-first.


def fetch_champion_file(client: httpx.Client, version: str) -> dict:
    response = client.get(f"/cdn/{version}/data/{LOCALE}/champion.json")
    response.raise_for_status()
    return response.json()


# --- Database ----------------------------------------------------------------------


def upsert_champions(session: Session, version: str, records: list[ChampionRecord]) -> int:
    """Insert or update every champion. Safe to run repeatedly (idempotent).

    "Upsert" = INSERT ... ON CONFLICT DO UPDATE: one statement that adds new champions
    and refreshes existing ones, so re-running a sync never creates duplicates.
    """
    session.execute(insert(Patch).values(version=version).on_conflict_do_nothing())
    # Re-stamp synced_at so this patch counts as the newest one. clock_timestamp() is
    # the real current time; now() would be the transaction's start time, which ties
    # when two syncs happen in the same transaction.
    session.execute(
        update(Patch).where(Patch.version == version).values(synced_at=func.clock_timestamp())
    )

    if records:
        rows = [
            {
                "id": r.id,
                "slug": r.slug,
                "name": r.name,
                "title": r.title,
                "tags": r.tags,
                "image_file": r.image_file,
                "patch": version,
            }
            for r in records
        ]
        statement = insert(Champion).values(rows)
        statement = statement.on_conflict_do_update(
            index_elements=[Champion.id],
            set_={
                column: statement.excluded[column]
                for column in ("slug", "name", "title", "tags", "image_file", "patch")
            },
        )
        session.execute(statement)
    return len(records)


def sync_champions(session: Session, client: httpx.Client) -> SyncResult:
    version = fetch_latest_version(client)
    records = parse_champions(fetch_champion_file(client, version))
    count = upsert_champions(session, version, records)
    session.commit()
    return SyncResult(version=version, champion_count=count)


def latest_synced_patch(session: Session) -> str | None:
    return session.scalar(select(Patch.version).order_by(Patch.synced_at.desc()).limit(1))


# --- Command-line entry point ------------------------------------------------------


def main(client_factory: Callable[[], httpx.Client] | None = None) -> int:
    """Sync once. Returns an exit code: 0 on success, 1 if Data Dragon can't be reached.

    `client_factory` exists for tests; normally we build a real client.
    """
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    from engine.db.session import get_session_factory

    make_client = client_factory or (lambda: httpx.Client(base_url=DDRAGON_BASE_URL, timeout=20))
    try:
        with make_client() as client, get_session_factory()() as session:
            result = sync_champions(session, client)
    except (httpx.HTTPError, OSError) as error:
        # One readable line instead of a traceback: start.cmd shows this to the user
        # and carries on with the champion data it already has.
        log.error("Could not reach Data Dragon: %s", error)
        return 1
    log.info("Synced %d champions from patch %s", result.champion_count, result.version)
    return 0


if __name__ == "__main__":
    sys.exit(main())
