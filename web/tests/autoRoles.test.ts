import { describe, expect, it } from "vitest";
import {
  draftReducer,
  effectiveRoles,
  initialDraftState,
  solveRoles,
} from "@/lib/draft";
import type { AutoPick, DraftAction, Role, RoleWeights } from "@/lib/draft";

const pick = (slot: number, championId: number, locked: Role | null = null): AutoPick => ({
  slot,
  championId,
  locked,
});
const W = (entries: [number, RoleWeights][]) => new Map(entries);
const NO_DATA = new Map<number, RoleWeights>();
const lanes = (m: Map<number, Role>) => [...m.entries()].sort((a, b) => a[0] - b[0]).map(([, r]) => r);

describe("solveRoles", () => {
  it("with no data, hands lanes out in pick order: top, jungle, mid, bottom, support", () => {
    const result = solveRoles([0, 1, 2, 3, 4].map((s) => pick(s, 100 + s)), NO_DATA);
    expect(lanes(result)).toEqual(["top", "jungle", "middle", "bottom", "support"]);
  });

  it("uses fewer than five picks too", () => {
    expect(lanes(solveRoles([pick(0, 1), pick(1, 2)], NO_DATA))).toEqual(["top", "jungle"]);
    expect(solveRoles([], NO_DATA).size).toBe(0);
  });

  it("a champion's typical lane wins over pick order", () => {
    const weights = W([[1, { bottom: 90, middle: 10 }]]);
    expect(solveRoles([pick(0, 1)], weights).get(0)).toBe("bottom");
  });

  it("treats a champion with missing or empty weights as no data", () => {
    const weights = W([[1, {}]]);
    expect(lanes(solveRoles([pick(0, 1), pick(1, 2)], weights))).toEqual(["top", "jungle"]);
  });

  it("resolves two bottom-heavy champions globally", () => {
    const weights = W([
      [1, { bottom: 60, support: 40 }],
      [2, { bottom: 95, support: 5 }],
    ]);
    const result = solveRoles([pick(0, 1), pick(1, 2)], weights);
    expect(result.get(1)).toBe("bottom"); // the stronger bottom share keeps it
    expect(result.get(0)).toBe("support"); // the other takes its next best lane
  });

  it("a later pick can re-assign an earlier auto pick", () => {
    const weights = W([
      [1, { bottom: 55, support: 45 }],
      [2, { bottom: 98, support: 2 }],
    ]);
    expect(solveRoles([pick(0, 1)], weights).get(0)).toBe("bottom");
    expect(solveRoles([pick(0, 1), pick(1, 2)], weights).get(0)).toBe("support");
  });

  it("never changes a locked lane and removes it from the others", () => {
    const weights = W([[2, { top: 100 }]]);
    const result = solveRoles([pick(0, 1, "top"), pick(1, 2)], weights);
    expect(result.get(0)).toBe("top");
    expect(result.get(1)).not.toBe("top");
  });

  it("keeps the earlier slot's lock when two picks lock the same lane", () => {
    const result = solveRoles([pick(0, 1, "middle"), pick(1, 2, "middle")], NO_DATA);
    expect(result.get(0)).toBe("middle");
    expect(result.get(1)).toBe("top"); // the ignored lock is solved like any other pick
  });

  it("gives five picks five different lanes", () => {
    const weights = W([1, 2, 3, 4, 5].map((id) => [id, { middle: 100 }] as [number, RoleWeights]));
    const result = solveRoles([0, 1, 2, 3, 4].map((s) => pick(s, s + 1)), weights);
    expect(new Set(result.values()).size).toBe(5);
  });
});

describe("effectiveRoles", () => {
  const run = (actions: DraftAction[]) => actions.reduce(draftReducer, initialDraftState());
  const select = (championId: number): DraftAction => ({ type: "select", championId });

  it("keeps the two sides independent and leaves empty slots null", () => {
    // 1 -> blue0, 2 -> red0
    const state = run([select(1), select(2)]);
    const result = effectiveRoles(state, W([[1, { bottom: 50 }], [2, { jungle: 50 }]]));
    expect(result.blue).toEqual(["bottom", null, null, null, null]);
    expect(result.red).toEqual(["jungle", null, null, null, null]);
  });

  it("applies manual locks from the draft state", () => {
    const state = run([
      select(1),
      { type: "assignRole", side: "blue", slot: 0, role: "support" },
    ]);
    expect(effectiveRoles(state, W([[1, { bottom: 99 }]])).blue[0]).toBe("support");
  });

  it("falls back to pick order with no data", () => {
    const state = run([1, 2, 3, 4, 5].map(select));
    // blue picks are ids 1, 4, 5; red picks are 2, 3
    const result = effectiveRoles(state, NO_DATA);
    expect(result.blue.slice(0, 3)).toEqual(["top", "jungle", "middle"]);
    expect(result.red.slice(0, 2)).toEqual(["top", "jungle"]);
  });
});
