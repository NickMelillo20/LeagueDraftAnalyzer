import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from engine.stats.__main__ import main
from tests.stats_helpers import BLUE, RED, add_match, add_one_sided_patch


class _Borrowed:
    """Lets a test hand its own rolled-back session to main() without main closing it."""

    def __init__(self, session: Session):
        self.session = session

    def __enter__(self) -> Session:
        return self.session

    def __exit__(self, *exc) -> None:
        return None


@pytest.fixture
def factory(db_session: Session):
    for table in (
        "synergy_stats",
        "matchup_stats",
        "champion_role_stats",
        "match_bans",
        "match_participants",
        "matches",
    ):
        db_session.execute(text(f"DELETE FROM {table}"))
    return lambda: _Borrowed(db_session)


def count(session: Session, table: str) -> int:
    return session.scalar(text(f"SELECT count(*) FROM {table}"))


def test_rebuild_fills_the_stats_tables_and_prints_counts(factory, db_session, capsys):
    add_one_sided_patch(db_session, "15.24", count=3)
    assert main(["rebuild"], session_factory=factory) == 0
    out = capsys.readouterr().out
    assert "Patch 15.24" in out
    assert "champion_role_stats 10" in out
    assert count(db_session, "champion_role_stats") == 10
    assert count(db_session, "matchup_stats") == 10
    assert count(db_session, "synergy_stats") == 40


def test_rebuild_twice_gives_the_same_result(factory, db_session):
    add_one_sided_patch(db_session, "15.24", count=3)
    main(["rebuild"], session_factory=factory)
    first = count(db_session, "synergy_stats")
    main(["rebuild"], session_factory=factory)
    assert count(db_session, "synergy_stats") == first


def test_rebuild_with_patch_only_touches_that_patch(factory, db_session, capsys):
    add_match(db_session, "a", "15.23", BLUE, RED)
    add_match(db_session, "b", "15.24", BLUE, RED)
    assert main(["rebuild", "--patch", "15.24"], session_factory=factory) == 0
    out = capsys.readouterr().out
    assert "Patch 15.24" in out and "15.23" not in out
    patches = db_session.scalars(text("SELECT DISTINCT patch FROM champion_role_stats")).all()
    assert patches == ["15.24"]


def test_rebuild_with_no_matches_says_so(factory, capsys):
    assert main(["rebuild"], session_factory=factory) == 0
    assert "crawl" in capsys.readouterr().out


def test_report_prints_the_quality_report(factory, db_session, capsys):
    add_one_sided_patch(db_session, "15.24", count=3)
    main(["rebuild"], session_factory=factory)
    capsys.readouterr()
    assert main(["report"], session_factory=factory) == 0
    out = capsys.readouterr().out
    assert "Data quality report" in out and "Patch 15.24" in out


def test_report_for_one_patch(factory, db_session, capsys):
    add_match(db_session, "a", "15.23", BLUE, RED)
    main(["rebuild"], session_factory=factory)
    capsys.readouterr()
    assert main(["report", "--patch", "15.23"], session_factory=factory) == 0
    assert "Patch 15.23" in capsys.readouterr().out


def test_unreachable_database_gives_one_friendly_line_and_exit_1(capsys):
    def broken():
        raise OperationalError("SELECT 1", {}, Exception("connection refused"))

    assert main(["report"], session_factory=broken) == 1
    out = capsys.readouterr().out.strip()
    assert "Could not reach the database" in out
    assert "Traceback" not in out


def test_really_unreachable_server_is_handled(capsys):
    # Port 1 has nothing listening, so the first query fails like a stopped database would.
    engine = create_engine(
        "postgresql+psycopg://lda@127.0.0.1:1/lda", connect_args={"connect_timeout": 2}
    )
    assert main(["rebuild"], session_factory=sessionmaker(bind=engine)) == 1
    assert "Could not reach the database" in capsys.readouterr().out


def test_no_riot_key_is_needed(factory, monkeypatch, capsys):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    assert main(["report"], session_factory=factory) == 0


def test_unknown_command_is_rejected():
    with pytest.raises(SystemExit) as exc:
        main(["explode"])
    assert exc.value.code == 2
