import { describe, expect, it } from "vitest";
import {
  DRAFT_ORDER,
  canSelect,
  currentStep,
  draftReducer,
  initialDraftState,
  isComplete,
  picksOf,
  unavailableIds,
} from "@/lib/draft";
import type { DraftAction, DraftState } from "@/lib/draft";

function run(actions: DraftAction[], from: DraftState = initialDraftState()): DraftState {
  return actions.reduce(draftReducer, from);
}

/** Selects champion ids 1..n in order. */
function selects(n: number): DraftAction[] {
  return Array.from({ length: n }, (_, i) => ({ type: "select", championId: i + 1 }));
}

// With ids 1..10 picked in order the slots fill like this (ranked snake draft):
//   1 blue0, 2 red0, 3 red1, 4 blue1, 5 blue2, 6 red2, 7 red3, 8 blue3, 9 blue4, 10 red4

describe("DRAFT_ORDER", () => {
  it("has 10 steps: five picks per side and no bans", () => {
    expect(DRAFT_ORDER).toHaveLength(10);
    for (const side of ["blue", "red"] as const) {
      expect(DRAFT_ORDER.filter((s) => s.side === side)).toHaveLength(5);
    }
  });

  it("follows the ranked solo-queue pick order exactly", () => {
    expect(DRAFT_ORDER.map((s) => s.side[0].toUpperCase()).join("")).toBe("BRRBBRRBBR");
  });

  it("numbers slots 0-4, unique per side, in order", () => {
    for (const side of ["blue", "red"] as const) {
      const slots = DRAFT_ORDER.filter((s) => s.side === side).map((s) => s.slot);
      expect(slots).toEqual([0, 1, 2, 3, 4]);
    }
  });
});

describe("initial state and selectors", () => {
  it("starts empty on blue's first pick", () => {
    const state = initialDraftState();
    expect(state.entries).toEqual([]);
    expect(currentStep(state)).toEqual({ side: "blue", slot: 0 });
    expect(isComplete(state)).toBe(false);
    expect(unavailableIds(state).size).toBe(0);
    expect(picksOf(state, "red").every((p) => p.championId === null && p.role === null)).toBe(true);
  });

  it("returns fresh role arrays per call so sides do not share state", () => {
    const a = initialDraftState();
    const b = initialDraftState();
    expect(a.roles.blue).not.toBe(a.roles.red);
    expect(a.roles.blue).not.toBe(b.roles.blue);
  });

  it("maps picks to the right side and slot", () => {
    const state = run(selects(3));
    expect(picksOf(state, "blue").map((p) => p.championId)).toEqual([1, null, null, null, null]);
    expect(picksOf(state, "red").map((p) => p.championId)).toEqual([2, 3, null, null, null]);
  });

  it("canSelect is false for used ids and true for free ones", () => {
    const state = run([{ type: "select", championId: 5 }]);
    expect(canSelect(state, 5)).toBe(false);
    expect(canSelect(state, 6)).toBe(true);
  });
});

describe("select", () => {
  it("advances to the next step", () => {
    const state = run([{ type: "select", championId: 1 }]);
    expect(state.entries).toEqual([1]);
    expect(currentStep(state)).toEqual({ side: "red", slot: 0 });
  });

  it("does not mutate the previous state", () => {
    const before = initialDraftState();
    draftReducer(before, { type: "select", championId: 1 });
    expect(before.entries).toEqual([]);
  });

  it("ignores a champion that is already picked", () => {
    const state = run(selects(3));
    expect(draftReducer(state, { type: "select", championId: 3 })).toBe(state);
  });

  it("ignores selections once the draft is complete", () => {
    const done = run(selects(10));
    expect(draftReducer(done, { type: "select", championId: 99 })).toBe(done);
  });
});

describe("assignRole (a manual lane lock)", () => {
  const afterBluePick = () => run(selects(1));

  it("locks a lane on an existing pick", () => {
    const state = draftReducer(afterBluePick(), {
      type: "assignRole",
      side: "blue",
      slot: 0,
      role: "top",
    });
    expect(picksOf(state, "blue")[0].role).toBe("top");
  });

  it("ignores a slot with no pick yet", () => {
    const state = afterBluePick();
    expect(draftReducer(state, { type: "assignRole", side: "blue", slot: 1, role: "top" })).toBe(
      state,
    );
    expect(draftReducer(state, { type: "assignRole", side: "red", slot: 0, role: "top" })).toBe(
      state,
    );
  });

  it("rejects a lane already locked by another pick on the same team", () => {
    let state = run(selects(4)); // blue has slots 0 and 1
    state = draftReducer(state, { type: "assignRole", side: "blue", slot: 0, role: "mid" as never });
    expect(picksOf(state, "blue")[0].role).toBeNull(); // invalid role string ignored
    state = draftReducer(state, { type: "assignRole", side: "blue", slot: 0, role: "middle" });
    const dup = draftReducer(state, { type: "assignRole", side: "blue", slot: 1, role: "middle" });
    expect(dup).toBe(state);
  });

  it("allows the same lane on both teams", () => {
    let state = run(selects(2));
    state = draftReducer(state, { type: "assignRole", side: "blue", slot: 0, role: "top" });
    state = draftReducer(state, { type: "assignRole", side: "red", slot: 0, role: "top" });
    expect(picksOf(state, "blue")[0].role).toBe("top");
    expect(picksOf(state, "red")[0].role).toBe("top");
  });

  it("lets a pick move to a different lane and unlocks with null", () => {
    let state = afterBluePick();
    state = draftReducer(state, { type: "assignRole", side: "blue", slot: 0, role: "top" });
    state = draftReducer(state, { type: "assignRole", side: "blue", slot: 0, role: "support" });
    expect(picksOf(state, "blue")[0].role).toBe("support");
    state = draftReducer(state, { type: "assignRole", side: "blue", slot: 0, role: null });
    expect(picksOf(state, "blue")[0].role).toBeNull();
  });

  it("frees a lane for another pick after it is unlocked", () => {
    let state = run(selects(4));
    state = draftReducer(state, { type: "assignRole", side: "blue", slot: 0, role: "top" });
    state = draftReducer(state, { type: "assignRole", side: "blue", slot: 0, role: null });
    state = draftReducer(state, { type: "assignRole", side: "blue", slot: 1, role: "top" });
    expect(picksOf(state, "blue")[1].role).toBe("top");
  });

  it("ignores an out-of-range or non-integer slot", () => {
    const state = afterBluePick();
    for (const slot of [-1, 5, 0.5, Number.NaN]) {
      expect(draftReducer(state, { type: "assignRole", side: "blue", slot, role: "top" })).toBe(
        state,
      );
    }
  });

  it("ignores an unknown side", () => {
    const state = afterBluePick();
    expect(
      draftReducer(state, { type: "assignRole", side: "green" as never, slot: 0, role: "top" }),
    ).toBe(state);
  });
});

describe("undo", () => {
  it("is a no-op on an empty draft", () => {
    const state = initialDraftState();
    expect(draftReducer(state, { type: "undo" })).toBe(state);
  });

  it("removes the last pick and frees its champion", () => {
    const state = run([...selects(2), { type: "undo" }]);
    expect(state.entries).toEqual([1]);
    expect(canSelect(state, 2)).toBe(true);
    expect(currentStep(state)?.side).toBe("red");
  });

  it("clears the lane lock of the pick that was removed", () => {
    let state = run(selects(1));
    state = draftReducer(state, { type: "assignRole", side: "blue", slot: 0, role: "jungle" });
    state = draftReducer(state, { type: "undo" });
    expect(state.roles.blue[0]).toBeNull();
    // Re-picking the slot starts with no lock.
    state = draftReducer(state, { type: "select", championId: 50 });
    expect(picksOf(state, "blue")[0].role).toBeNull();
  });

  it("keeps lane locks of other picks when undoing a pick", () => {
    let state = run(selects(3)); // B0, R0, R1
    state = draftReducer(state, { type: "assignRole", side: "blue", slot: 0, role: "top" });
    state = draftReducer(state, { type: "assignRole", side: "red", slot: 0, role: "bottom" });
    state = draftReducer(state, { type: "undo" }); // removes R1
    expect(picksOf(state, "blue")[0].role).toBe("top");
    expect(picksOf(state, "red")[0].role).toBe("bottom");
  });

  it("works from a completed draft", () => {
    const done = run(selects(10));
    const state = draftReducer(done, { type: "undo" });
    expect(isComplete(state)).toBe(false);
    expect(state.entries).toHaveLength(9);
  });
});

describe("reset", () => {
  it("returns to an empty draft, including lane locks", () => {
    let state = run(selects(1));
    state = draftReducer(state, { type: "assignRole", side: "blue", slot: 0, role: "top" });
    expect(draftReducer(state, { type: "reset" })).toEqual(initialDraftState());
  });
});

describe("full draft", () => {
  it("is complete after 10 picks with no current step", () => {
    const done = run(selects(10));
    expect(isComplete(done)).toBe(true);
    expect(currentStep(done)).toBeNull();
    expect(unavailableIds(done).size).toBe(10);
    expect(canSelect(done, 99)).toBe(false);
    for (const side of ["blue", "red"] as const) {
      expect(picksOf(done, side).every((p) => p.championId !== null)).toBe(true);
    }
  });

  it("allows locking all five lanes of a team", () => {
    let state = run(selects(10));
    const lanes = ["top", "jungle", "middle", "bottom", "support"] as const;
    lanes.forEach((role, slot) => {
      state = draftReducer(state, { type: "assignRole", side: "blue", slot, role });
    });
    expect(picksOf(state, "blue").map((p) => p.role)).toEqual([...lanes]);
  });
});
