// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { DataBannerView } from "@/components/DataBanner";
import type { DataSummary } from "@/lib/engine";

afterEach(cleanup);

const SUMMARY: DataSummary = {
  matches: 12345,
  ignored_matches: 0,
  players: 1502,
  lowest_tier: "Emerald",
  patches: 3,
  newest_patch: "15.24",
  newest_patch_matches: 4100,
  first_game: "2026-11-20T10:00:00Z",
  last_game: "2026-12-14T18:30:00Z",
};

describe("DataBannerView", () => {
  it("says it is NA, the lowest tier found, and ranked solo/duo only, with the counts", () => {
    render(<DataBannerView summary={SUMMARY} />);
    const banner = screen.getByLabelText("Data behind the numbers");

    expect(banner.textContent).toContain("NA");
    expect(banner.textContent).toContain("Emerald+");
    expect(banner.textContent).toContain("Ranked solo/duo");
    expect(banner.textContent).toContain("12,345 matches");
    expect(banner.textContent).toContain("1,502 players");
    expect(banner.textContent).toContain("Patch 15.24: 4,100 games");
    expect(banner.title).toContain("2026-11-20 to 2026-12-14");
  });

  it("mentions ignored matches only when there are some", () => {
    const { rerender } = render(<DataBannerView summary={SUMMARY} />);
    expect(screen.getByLabelText("Data behind the numbers").title).not.toContain("ignored");

    rerender(<DataBannerView summary={{ ...SUMMARY, ignored_matches: 7 }} />);
    expect(screen.getByLabelText("Data behind the numbers").title).toContain("7 stored matches");
  });

  it("tells you what to do when there is no data yet", () => {
    render(<DataBannerView summary={{ ...SUMMARY, matches: 0, players: 0, newest_patch: null }} />);
    expect(screen.getByText(/No match data yet/)).toBeDefined();
  });
});
