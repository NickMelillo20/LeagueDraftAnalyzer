import { describe, expect, it } from "vitest";

import { draftReducer, initialDraftState } from "@/lib/draft";
import type { DraftAction, DraftState } from "@/lib/draft";
import {
  buildRecommendRequest,
  canRecommend,
  defaultTarget,
  formatScore,
  formatWinRate,
  parseRecommendRequest,
} from "@/lib/recommend";

function play(...actions: DraftAction[]): DraftState {
  return actions.reduce(draftReducer, initialDraftState());
}
const select = (championId: number): DraftAction => ({ type: "select", championId });


describe("buildRecommendRequest", () => {
  it("sends the side, lane and limit for an empty draft", () => {
    const request = buildRecommendRequest(initialDraftState(), "blue", "top");

    expect(request).toEqual({
      side: "blue",
      role: "top",
      blue: { picks: [], bans: [] },
      red: { picks: [], bans: [] },
      limit: 5,
    });
  });

  it("never sends bans (this app does not use them)", () => {
    const request = buildRecommendRequest(play(select(1), select(2)), "blue", "top");

    expect(request.blue.bans).toEqual([]);
    expect(request.red.bans).toEqual([]);
  });

  it("sends only filled picks, with their lane or null when unassigned", () => {
    const state = play(
      select(21), // blue pick 1
      select(22), // red pick 1
      { type: "assignRole", side: "blue", slot: 0, role: "middle" },
    );
    const request = buildRecommendRequest(state, "red", "jungle", 3);

    expect(request.blue.picks).toEqual([{ champion_id: 21, role: "middle" }]);
    expect(request.red.picks).toEqual([{ champion_id: 22, role: null }]);
    expect(request.limit).toBe(3);
  });
});

describe("canRecommend", () => {
  it("is true until the draft is complete", () => {
    expect(canRecommend(initialDraftState())).toBe(true);
    const full = play(...Array.from({ length: 10 }, (_, i) => select(i + 1)));
    expect(canRecommend(full)).toBe(false);
  });
});

describe("defaultTarget", () => {
  it("starts with blue and the first lane", () => {
    expect(defaultTarget(initialDraftState())).toEqual({ side: "blue", role: "top" });
  });

  it("follows the side that acts next and skips lanes already used", () => {
    const state = play(
      select(21), // blue pick 1 (done), next is red pick 1
      select(22),
      { type: "assignRole", side: "red", slot: 0, role: "top" },
    );

    // The next step is red pick 2, and red already has top.
    expect(defaultTarget(state)).toEqual({ side: "red", role: "jungle" });
  });

  it("stays on your own team between turns when you say which team you are", () => {
    const state = play(select(21), select(22)); // next up is red pick 2
    expect(defaultTarget(state, "blue")).toEqual({ side: "blue", role: "top" });
    expect(defaultTarget(play(select(21), { type: "assignRole", side: "blue", slot: 0, role: "top" }), "blue")).toEqual({
      side: "blue",
      role: "jungle",
    });
  });

  it("falls back to blue/top once the draft is complete", () => {
    const full = play(...Array.from({ length: 10 }, (_, i) => select(i + 1)));
    expect(defaultTarget(full).side).toBe("blue");
  });
});

describe("parseRecommendRequest", () => {
  const valid = {
    side: "blue",
    role: "top",
    blue: { picks: [{ champion_id: 1, role: "top" }, { champion_id: 2 }], bans: [3] },
    red: { picks: [], bans: [] },
  };

  it("accepts a well-formed body, normalises a missing lane to null and defaults the limit", () => {
    expect(parseRecommendRequest(valid)).toEqual({
      ...valid,
      limit: 5,
      blue: { picks: [{ champion_id: 1, role: "top" }, { champion_id: 2, role: null }], bans: [3] },
    });
  });

  it.each([
    ["not an object", "nope"],
    ["an array", []],
    ["null", null],
    ["bad side", { ...valid, side: "green" }],
    ["bad role", { ...valid, role: "carry" }],
    ["missing team", { ...valid, red: undefined }],
    ["picks not an array", { ...valid, blue: { picks: {}, bans: [] } }],
    ["non-integer champion id", { ...valid, blue: { picks: [{ champion_id: 1.5 }], bans: [] } }],
    ["bad pick lane", { ...valid, blue: { picks: [{ champion_id: 1, role: "adc" }], bans: [] } }],
    ["bad ban", { ...valid, blue: { picks: [], bans: ["x"] } }],
    ["limit too big", { ...valid, limit: 11 }],
    ["limit zero", { ...valid, limit: 0 }],
    ["patch not a string", { ...valid, patch: 15 }],
  ])("rejects %s", (_name, body) => {
    expect(parseRecommendRequest(body)).toBeNull();
  });

  it("keeps a valid limit and patch", () => {
    expect(parseRecommendRequest({ ...valid, limit: 8, patch: "15.24" })).toMatchObject({
      limit: 8,
      patch: "15.24",
    });
  });
});

describe("formatting", () => {
  it("formats score as signed percentage points", () => {
    expect(formatScore(3.24)).toBe("+3.2");
    expect(formatScore(-1.46)).toBe("-1.5");
    expect(formatScore(0)).toBe("0.0");
    expect(formatScore(0.01)).toBe("0.0"); // rounds to zero: no misleading sign
  });

  it("formats a win rate as a percentage", () => {
    expect(formatWinRate(0.541)).toBe("54.1%");
    expect(formatWinRate(0.5)).toBe("50.0%");
  });
});
