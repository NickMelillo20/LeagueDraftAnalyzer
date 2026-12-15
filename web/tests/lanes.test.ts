import { describe, expect, it } from "vitest";

import { draftReducer, initialDraftState } from "@/lib/draft";
import type { DraftAction } from "@/lib/draft";
import { buildLaneRequest, chipFor, describeLane, parseLaneRequest } from "@/lib/lanes";
import type { LaneMatchup } from "@/lib/lanes";

const play = (...actions: DraftAction[]) => actions.reduce(draftReducer, initialDraftState());
const select = (championId: number): DraftAction => ({ type: "select", championId });
const lock = (side: "blue" | "red", slot: number, role: "top" | "jungle"): DraftAction => ({
  type: "assignRole",
  side,
  slot,
  role,
});

function lane(partial: Partial<LaneMatchup>): LaneMatchup {
  return {
    role: "top",
    blue_id: 1,
    red_id: 2,
    games: 200,
    blue_win_rate: 0.5,
    edge: 0,
    level: "even",
    favors: null,
    low_data: false,
    ...partial,
  };
}

describe("buildLaneRequest", () => {
  it("is null until some lane has a champion on both sides", () => {
    expect(buildLaneRequest(initialDraftState())).toBeNull();
    // Blue picks first: one champion on blue, none on red.
    expect(buildLaneRequest(play(select(1), lock("blue", 0, "top")))).toBeNull();
  });

  it("includes only lanes where both teams have a champion, in lane order", () => {
    // 1 -> blue0, 2 -> red0, 3 -> red1: both blue0/red0 locked top; red1 locked jungle only.
    const state = play(
      select(1),
      select(2),
      select(3),
      lock("blue", 0, "top"),
      lock("red", 0, "top"),
      lock("red", 1, "jungle"),
    );
    expect(buildLaneRequest(state)).toEqual({ lanes: [{ role: "top", blue_id: 1, red_id: 2 }] });
  });
});

describe("parseLaneRequest", () => {
  const ok = { lanes: [{ role: "top", blue_id: 1, red_id: 2 }] };

  it("accepts a good body and an empty list", () => {
    expect(parseLaneRequest(ok)).toEqual(ok);
    expect(parseLaneRequest({ lanes: [] })).toEqual({ lanes: [] });
  });

  it("rejects malformed bodies", () => {
    for (const bad of [
      null,
      [],
      {},
      { lanes: "x" },
      { lanes: [{ role: "mid", blue_id: 1, red_id: 2 }] },
      { lanes: [{ role: "top", blue_id: 0, red_id: 2 }] },
      { lanes: [{ role: "top", blue_id: 1, red_id: 1 }] },
      { lanes: Array.from({ length: 6 }, () => ({ role: "top", blue_id: 1, red_id: 2 })) },
    ]) {
      expect(parseLaneRequest(bad)).toBeNull();
    }
  });
});

describe("describeLane", () => {
  const blueMajor = lane({ edge: 6.2, level: "major", favors: "blue" });
  const redClear = lane({ edge: -2.4, level: "clear", favors: "red" });

  it("names the team that is ahead when you are not on a team", () => {
    expect(describeLane(blueMajor, null)).toEqual({
      tone: "blue",
      label: "Blue ahead",
      points: "+6.2",
      strength: "major",
    });
    expect(describeLane(redClear, null)).toMatchObject({ tone: "red", label: "Red ahead", points: "+2.4" });
  });

  it("calls a lane Strong or Weak from your side's view", () => {
    expect(describeLane(blueMajor, "blue")).toMatchObject({ tone: "good", label: "Strong", points: "+6.2" });
    expect(describeLane(blueMajor, "red")).toMatchObject({ tone: "bad", label: "Weak", points: "-6.2", strength: "major" });
    expect(describeLane(redClear, "red")).toMatchObject({ tone: "good", strength: "clear" });
  });

  it("stays quiet for even lanes and missing data", () => {
    expect(describeLane(lane({}), "blue")).toMatchObject({ tone: "even", label: "Even", strength: null });
    expect(describeLane(lane({ level: "no_data", games: 0 }), "blue")).toMatchObject({
      tone: "none",
      label: "No data",
      points: "",
    });
  });
});

describe("chipFor", () => {
  it("is signed from the card owner's side and flags major lanes", () => {
    const major = lane({ edge: 5, level: "major", favors: "blue" });
    expect(chipFor(major, "blue")).toEqual({ good: true, points: "+5.0", major: true });
    expect(chipFor(major, "red")).toEqual({ good: false, points: "-5.0", major: true });
  });

  it("has nothing to say about an even lane", () => {
    expect(chipFor(lane({}), "blue")).toBeNull();
  });
});
