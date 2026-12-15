import { describe, expect, it } from "vitest";

import { ROLES, draftReducer, initialDraftState } from "@/lib/draft";
import type { DraftAction, DraftState, Side } from "@/lib/draft";
import {
  buildPredictRequest,
  describeAccuracy,
  formatCount,
  formatPercent,
  formatPoints,
  isReadyToPredict,
  parsePredictRequest,
  verdict,
} from "@/lib/predict";
import type { ModelInfo } from "@/lib/predict";

function play(...actions: DraftAction[]): DraftState {
  return actions.reduce(draftReducer, initialDraftState());
}
const select = (championId: number): DraftAction => ({ type: "select", championId });
const assign = (side: Side, slot: number, role: (typeof ROLES)[number] | null): DraftAction => ({
  type: "assignRole",
  side,
  slot,
  role,
});

// Ranked pick order: B | R R | B B | R R | B B | R
// (champions 11-20). So blue picks 11, 14, 15, 18, 19 and red picks 12, 13, 16, 17, 20.
const tenPicks = Array.from({ length: 10 }, (_, i) => select(i + 11));
const allLanes: DraftAction[] = (["blue", "red"] as const).flatMap((side) =>
  ROLES.map((role, slot) => assign(side, slot, role)),
);

const fullDraft = () => play(...tenPicks, ...allLanes);

describe("buildPredictRequest", () => {
  it("is null for an empty draft", () => {
    expect(buildPredictRequest(initialDraftState())).toBeNull();
    expect(isReadyToPredict(initialDraftState())).toBe(false);
  });

  it("is null while picks are still missing, even if lanes are assigned", () => {
    const state = play(...tenPicks.slice(0, 9), ...allLanes.filter((a) => a.type === "assignRole" && !(a.side === "red" && a.slot === 4)));
    expect(buildPredictRequest(state)).toBeNull();
  });

  it("is null when all ten picks are made but no lanes are assigned", () => {
    expect(buildPredictRequest(play(...tenPicks))).toBeNull();
  });

  it("is null when one pick on one team has no lane", () => {
    const withoutOne = allLanes.filter((a) => !(a.type === "assignRole" && a.side === "blue" && a.slot === 2));
    expect(buildPredictRequest(play(...tenPicks, ...withoutOne))).toBeNull();
  });

  it("returns champions by lane for both teams once everything is assigned", () => {
    const request = buildPredictRequest(fullDraft());

    expect(request).toEqual({
      blue: { top: 11, jungle: 14, middle: 15, bottom: 18, support: 19 },
      red: { top: 12, jungle: 13, middle: 16, bottom: 17, support: 20 },
    });
    expect(isReadyToPredict(fullDraft())).toBe(true);
  });

  it("follows lane changes (a pick moved to another lane)", () => {
    // Swap blue's top and support picks: free the lanes first, then reassign.
    const swapped = play(
      
      ...tenPicks,
      ...allLanes,
      assign("blue", 0, null),
      assign("blue", 4, "top"),
      assign("blue", 0, "support"),
    );

    expect(buildPredictRequest(swapped)?.blue).toEqual({
      top: 19,
      jungle: 14,
      middle: 15,
      bottom: 18,
      support: 11,
    });
  });

  it("is null for an empty draft", () => {
    expect(buildPredictRequest(play())).toBeNull();
  });
});

describe("parsePredictRequest", () => {
  const lanes = (start: number) => ({
    top: start,
    jungle: start + 1,
    middle: start + 2,
    bottom: start + 3,
    support: start + 4,
  });
  const valid = { blue: lanes(1), red: lanes(6) };

  it("accepts a well-formed request", () => {
    expect(parsePredictRequest(valid)).toEqual(valid);
  });

  it("rejects non-objects and missing teams", () => {
    expect(parsePredictRequest(null)).toBeNull();
    expect(parsePredictRequest("x")).toBeNull();
    expect(parsePredictRequest([])).toBeNull();
    expect(parsePredictRequest({ blue: lanes(1) })).toBeNull();
  });

  it("rejects a missing lane or a bad champion id", () => {
    expect(parsePredictRequest({ ...valid, blue: { ...lanes(1), support: undefined } })).toBeNull();
    expect(parsePredictRequest({ ...valid, red: { ...lanes(6), top: 0 } })).toBeNull();
    expect(parsePredictRequest({ ...valid, red: { ...lanes(6), top: 1.5 } })).toBeNull();
    expect(parsePredictRequest({ ...valid, red: { ...lanes(6), top: "12" } })).toBeNull();
  });

  it("rejects a champion that appears twice across the two teams", () => {
    expect(parsePredictRequest({ blue: lanes(1), red: lanes(5) })).toBeNull();
  });

  it("drops unknown extra fields", () => {
    expect(parsePredictRequest({ ...valid, extra: 1 })).toEqual(valid);
  });
});

describe("formatting", () => {
  it("formats probabilities with one decimal", () => {
    expect(formatPercent(0.5432)).toBe("54.3%");
    expect(formatPercent(0.5)).toBe("50.0%");
    expect(formatPercent(1)).toBe("100.0%");
  });

  it("signs point shifts and leaves zero unsigned", () => {
    expect(formatPoints(2.14)).toBe("+2.1");
    expect(formatPoints(-0.84)).toBe("-0.8");
    expect(formatPoints(0)).toBe("0.0");
    expect(formatPoints(0.04)).toBe("0.0");
    expect(formatPoints(-0.04)).toBe("0.0");
  });

  it("groups thousands", () => {
    expect(formatCount(1204)).toBe("1,204");
  });
});

const model = (overrides: Partial<ModelInfo> = {}): ModelInfo => ({
  trained_at: "2026-12-14T20:00:00Z",
  serving_matches: 5000,
  train_matches: 3500,
  test_matches: 1204,
  test_accuracy: 0.543,
  test_accuracy_ci_low: 0.515,
  test_accuracy_ci_high: 0.571,
  baseline_accuracy: 0.52,
  patches: ["16.23", "16.24"],
  ...overrides,
});

describe("describeAccuracy", () => {
  it("states the games, the accuracy and the 95% range in one sentence", () => {
    expect(describeAccuracy(model())).toBe(
      "On 1,204 games it had never seen, the model was right 54.3% of the time (95% range 51.5%–57.1%).",
    );
  });
});

describe("verdict", () => {
  it("says 'not yet clearly better than chance' when the range reaches 50%", () => {
    expect(verdict(model({ test_accuracy_ci_low: 0.49 }))).toMatch(/not yet clearly better than chance/i);
    // Straddling exactly at the boundary counts as not clear.
    expect(verdict(model({ test_accuracy_ci_low: 0.5 }))).toMatch(/not yet clearly better than chance/i);
  });

  it("says it does not beat the baseline when accuracy is at or below it", () => {
    expect(verdict(model({ test_accuracy: 0.52, baseline_accuracy: 0.52 }))).toMatch(
      /does not beat the simple baseline/i,
    );
    expect(verdict(model({ test_accuracy: 0.51, baseline_accuracy: 0.53, test_accuracy_ci_low: 0.505 }))).toMatch(
      /does not beat the simple baseline/i,
    );
  });

  it("only claims an edge when the range is above 50% and it beats the baseline, and still hedges", () => {
    const text = verdict(model());
    expect(text).toMatch(/clearly better than chance/i);
    expect(text).toMatch(/still far from certain/i);
  });

  it("checks chance before the baseline (the weaker claim wins)", () => {
    const text = verdict(model({ test_accuracy_ci_low: 0.48, test_accuracy: 0.51, baseline_accuracy: 0.55 }));
    expect(text).toMatch(/not yet clearly better than chance/i);
  });
});
