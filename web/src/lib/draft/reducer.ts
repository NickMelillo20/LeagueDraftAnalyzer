import { DRAFT_ORDER } from "./order";
import { ROLES, SIDES } from "./types";
import type { DraftAction, DraftState, Role, Side, Step } from "./types";

export function initialDraftState(): DraftState {
  return {
    entries: [],
    roles: {
      blue: Array<Role | null>(5).fill(null),
      red: Array<Role | null>(5).fill(null),
    },
  };
}

// ---- Reading the state (selectors) -----------------------------------------

/** The step waiting for input, or null once all 10 picks are done. */
export function currentStep(state: DraftState): Step | null {
  return DRAFT_ORDER[state.entries.length] ?? null;
}

export function isComplete(state: DraftState): boolean {
  return state.entries.length >= DRAFT_ORDER.length;
}

/** Ids already picked; none of them can be chosen again. */
export function unavailableIds(state: DraftState): Set<number> {
  return new Set(state.entries);
}

export interface PickView {
  slot: number;
  championId: number | null;
  role: Role | null;
}

export function picksOf(state: DraftState, side: Side): PickView[] {
  const champs: (number | null)[] = Array(5).fill(null);
  state.entries.forEach((championId, index) => {
    const step = DRAFT_ORDER[index];
    if (step.side === side) champs[step.slot] = championId;
  });
  return champs.map((championId, slot) => ({
    slot,
    championId,
    role: state.roles[side][slot],
  }));
}

export function canSelect(state: DraftState, championId: number): boolean {
  return !isComplete(state) && !unavailableIds(state).has(championId);
}

// ---- Changing the state (reducer) ------------------------------------------

/**
 * Pure reducer. Invalid actions return the same state object, so the UI
 * can never reach an impossible draft (duplicate champion, two players in one lane...).
 */
export function draftReducer(state: DraftState, action: DraftAction): DraftState {
  switch (action.type) {
    case "select": {
      if (!canSelect(state, action.championId)) return state;
      return { ...state, entries: [...state.entries, action.championId] };
    }
    case "assignRole": {
      const { side, slot, role } = action;
      if (!SIDES.includes(side) || !Number.isInteger(slot) || slot < 0 || slot > 4) return state;
      // The pick must exist before it can be given a lane.
      if (picksOf(state, side)[slot].championId === null) return state;
      if (role !== null) {
        if (!ROLES.includes(role)) return state;
        // One locked champion per lane per team.
        const taken = state.roles[side].some((r, i) => r === role && i !== slot);
        if (taken) return state;
      }
      const sideRoles = [...state.roles[side]];
      sideRoles[slot] = role;
      return { ...state, roles: { ...state.roles, [side]: sideRoles } };
    }
    case "undo": {
      if (state.entries.length === 0) return state;
      const lastIndex = state.entries.length - 1;
      const step = DRAFT_ORDER[lastIndex];
      const roles = state.roles;
      // Removing a pick also removes the lane lock that was set on it.
      const nextRoles = {
        ...roles,
        [step.side]: roles[step.side].map((r, i) => (i === step.slot ? null : r)),
      };
      return { entries: state.entries.slice(0, -1), roles: nextRoles };
    }
    case "reset":
      return initialDraftState();
  }
}
