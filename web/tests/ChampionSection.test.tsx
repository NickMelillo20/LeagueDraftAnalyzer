// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ChampionSectionView } from "@/components/champions/ChampionSection";

import { SAMPLE_CHAMPIONS } from "./fixtures/champions";

vi.mock("next/image", () => ({
  default: ({ src, alt }: { src: string; alt: string }) => (
    // eslint-disable-next-line @next/next/no-img-element
    <img src={src} alt={alt} />
  ),
}));

// DraftBoard is covered by its own tests; here we only check what the section hands it.
vi.mock("@/components/draft/DraftBoard", () => ({
  DraftBoard: ({ champions, patch }: { champions: unknown[]; patch: string }) => (
    <div data-testid="draft-board">
      board for patch {patch} with {champions.length} champions
    </div>
  ),
}));

afterEach(cleanup);

describe("ChampionSectionView", () => {
  it("hands the patch and champions to the draft board when data loads", () => {
    render(
      <ChampionSectionView
        result={{ ok: true, data: { patch: "15.24.1", champions: SAMPLE_CHAMPIONS, role_games_patch: null } }}
      />,
    );

    expect(screen.getByTestId("draft-board").textContent).toBe(
      "board for patch 15.24.1 with 4 champions",
    );
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("explains how to sync when there is no data yet", () => {
    render(<ChampionSectionView result={{ ok: true, data: { patch: null, champions: [], role_games_patch: null } }} />);

    const alert = screen.getByRole("alert");
    expect(alert.textContent).toContain("No champion data yet");
    expect(alert.textContent).toContain("uv run python -m engine.ingest.ddragon");
    // `cd engine;` only works in PowerShell, not cmd.exe, so it must not be suggested.
    expect(alert.textContent).not.toContain("cd engine;");
  });

  it("suggests start.cmd when the engine is offline", () => {
    render(
      <ChampionSectionView
        result={{ ok: false, failure: { kind: "offline", reason: "Engine is not running" } }}
      />,
    );

    const alert = screen.getByRole("alert");
    expect(alert.textContent).toContain("Engine is not running");
    expect(alert.textContent).toContain("start.cmd");
  });

  it("points at the database on a 5xx", () => {
    render(
      <ChampionSectionView
        result={{
          ok: false,
          failure: {
            kind: "server_error",
            status: 500,
            reason: "Engine error (is the database running?)",
          },
        }}
      />,
    );

    const alert = screen.getByRole("alert");
    expect(alert.textContent).toContain("is the database running?");
    expect(alert.textContent).toContain("PostgreSQL");
    expect(alert.textContent).not.toContain("start.cmd");
  });
});
