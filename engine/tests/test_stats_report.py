import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from engine.db.models import Champion, Patch
from engine.stats.aggregate import rebuild_all, rebuild_patch_stats
from engine.stats.report import (
    MIN_MATCHES_PER_PATCH,
    build_report,
    format_report,
)
from tests.stats_helpers import BLUE, RED, add_match, add_one_sided_patch


@pytest.fixture
def clean(db_session: Session) -> Session:
    # The dev/test database may hold data from other tests' committed state; these tests
    # only rely on rows they create in their own rolled-back transaction, so clear first.
    for table in (
        "synergy_stats",
        "matchup_stats",
        "champion_role_stats",
        "match_bans",
        "match_participants",
        "matches",
    ):
        db_session.execute(text(f"DELETE FROM {table}"))
    return db_session


def test_empty_database_warns_to_run_the_crawl(clean):
    report = build_report(clean)
    assert report.patches == []
    assert any("crawl" in w.lower() for w in report.warnings)
    assert "No data" in format_report(report)


def test_patch_summary(clean):
    add_one_sided_patch(clean, "15.24", count=40)
    rebuild_patch_stats(clean, "15.24")
    report = build_report(clean)
    [patch] = report.patches
    assert patch.patch == "15.24"
    assert patch.matches == 40
    assert patch.players == 40 * 10  # every participant row has its own puuid in the helper
    assert patch.first_game < patch.last_game


def test_small_patch_gets_a_noisy_warning(clean):
    add_one_sided_patch(clean, "15.24", count=40)
    rebuild_patch_stats(clean, "15.24")
    warnings = build_report(clean).warnings
    assert any("40 matches" in w and str(MIN_MATCHES_PER_PATCH) in w for w in warnings)


def test_matches_without_stats_rows_tell_you_to_rebuild(clean):
    add_one_sided_patch(clean, "15.24", count=5)
    report = build_report(clean)
    assert any("rebuild" in w for w in report.warnings)
    assert report.patches[0].champion_role_rows == 0
    assert report.patches[0].low_data_share is None


def test_role_coverage_and_low_data_share(clean):
    add_one_sided_patch(clean, "15.24", count=40)
    # One extra game with brand-new champions in every role: all of those rows are low data.
    add_match(clean, "extra", "15.24", [21, 22, 23, 24, 25], [31, 32, 33, 34, 35], minutes=99)
    rebuild_patch_stats(clean, "15.24")
    [patch] = build_report(clean).patches
    assert [r.role for r in patch.roles] == ["top", "jungle", "middle", "bottom", "support"]
    for coverage in patch.roles:
        assert coverage.champions_seen == 4  # blue, red, extra blue, extra red
        assert coverage.champions_with_enough_games == 2
    assert patch.champion_role_rows == 20
    assert patch.low_data_share == pytest.approx(0.5)


def test_matchup_and_synergy_coverage(clean):
    add_one_sided_patch(clean, "15.24", count=40)
    add_match(clean, "extra", "15.24", [21, 22, 23, 24, 25], [31, 32, 33, 34, 35], minutes=99)
    rebuild_patch_stats(clean, "15.24")
    [patch] = build_report(clean).patches
    # 10 matchup rows per game-pair: 5 roles x 2 directions; half come from the 40-game pair.
    assert patch.matchup_rows == 20
    assert patch.matchup_covered_share == pytest.approx(0.5)
    assert patch.synergy_rows > 0
    assert 0 < patch.synergy_covered_share < 1


def test_top_and_bottom_use_smoothed_rates_and_champion_names(clean):
    clean.add(Patch(version="16.1.1"))
    clean.flush()
    for champion_id, name in ((1, "Garen"), (11, "Teemo")):
        clean.add(
            Champion(
                id=champion_id,
                slug=name,
                name=name,
                title="t",
                tags=["Fighter"],
                image_file=f"{name}.png",
                patch="16.1.1",
            )
        )
    clean.flush()
    add_one_sided_patch(clean, "15.24", count=40)
    rebuild_patch_stats(clean, "15.24")
    [patch] = build_report(clean).patches
    assert {row.champion_id for row in patch.top} == set(BLUE)
    assert {row.champion_id for row in patch.bottom} == set(RED)
    best = patch.top[0]
    assert best.raw_rate == 1.0
    assert best.smoothed_rate == pytest.approx((40 + 15) / 70)
    assert best.games == 40
    assert patch.bottom[0].smoothed_rate < 0.5
    # Names come from the champions table; champions it doesn't know fall back to the id.
    by_id = {row.champion_id: row.name for row in patch.top + patch.bottom}
    assert by_id[1] == "Garen"
    assert by_id[11] == "Teemo"
    assert by_id[2] == "2"
    text = format_report(build_report(clean))
    assert "Garen" in text and "Teemo" in text


def test_champions_below_the_threshold_are_not_ranked(clean):
    add_match(clean, "only", "15.24", BLUE, RED)
    rebuild_patch_stats(clean, "15.24")
    [patch] = build_report(clean).patches
    assert patch.top == []
    assert patch.bottom == []
    assert "not enough" in format_report(build_report(clean))


def test_patches_are_ordered_numerically_newest_first(clean):
    for patch in ("15.9", "15.10", "15.2"):
        add_match(clean, f"m-{patch}", patch, BLUE, RED)
    rebuild_all(clean)
    assert [p.patch for p in build_report(clean).patches] == ["15.10", "15.9", "15.2"]


def test_patch_filter_limits_the_report(clean):
    add_match(clean, "a", "15.23", BLUE, RED)
    add_match(clean, "b", "15.24", BLUE, RED)
    rebuild_all(clean)
    [only] = build_report(clean, "15.23").patches
    assert only.patch == "15.23" and only.matches == 1


def test_unknown_patch_reports_no_matches(clean):
    report = build_report(clean, "99.1")
    assert report.patches[0].matches == 0
    assert any("no matches" in w.lower() for w in report.warnings)


def test_format_report_is_plain_text_with_the_main_sections(clean):
    add_one_sided_patch(clean, "15.24", count=40)
    rebuild_patch_stats(clean, "15.24")
    text = format_report(build_report(clean))
    for expected in ("Data quality report", "Patch 15.24", "Matchups:", "Synergies:", "Warnings:"):
        assert expected in text
