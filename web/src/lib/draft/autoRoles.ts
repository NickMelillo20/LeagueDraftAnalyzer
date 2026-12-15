// Automatic lane assignment. Pure maths, no React, no fetching, no hardcoded champion data.
//
// The user should not have to tell the app which lane every champion plays. We work it
// out from how often each champion was really played in each lane (the engine's
// `role_games`, from the crawled matches), and from the order the champions were picked
// when there is no data to go on.
//
// Locked lanes (set by hand) are never changed. The remaining picks are solved TOGETHER,
// not one by one: if two champions are both usually bottom, the one who is more of a
// bottom player keeps it and the other moves to its next best lane.

import { ROLES } from "./types";
import type { DraftState, Role, Side } from "./types";
import { picksOf } from "./reducer";

/** Games a champion was played in each lane. Missing or empty means "no data". */
export type RoleWeights = Partial<Record<Role, number>>;

export interface AutoPick {
  /** The pick slot on its team (0-4); lower slots were picked earlier. */
  slot: number;
  championId: number;
  /** A lane the user set by hand, or null to let the solver decide. */
  locked: Role | null;
}

const EPSILON = 1e-9;

/**
 * Log-likelihood of a champion being played in `role`, with +0.5 per lane smoothing so a
 * lane with zero games is unlikely but never impossible. A champion with no data scores
 * the same in every lane, so only pick order can decide.
 */
function logShare(weights: RoleWeights | undefined, role: Role): number {
  const total = ROLES.reduce((sum, r) => sum + (weights?.[r] ?? 0), 0);
  return Math.log(((weights?.[role] ?? 0) + 0.5) / (total + 2.5));
}

/** Returns slot -> lane, giving every pick exactly one distinct lane. */
export function solveRoles(
  picks: readonly AutoPick[],
  weights: ReadonlyMap<number, RoleWeights>,
): Map<number, Role> {
  const ordered = [...picks].sort((a, b) => a.slot - b.slot);
  const result = new Map<number, Role>();
  const claimed = new Set<Role>();

  // 1. Locks win. If two picks lock the same lane, the earlier slot keeps it.
  for (const pick of ordered) {
    if (pick.locked !== null && !claimed.has(pick.locked)) {
      claimed.add(pick.locked);
      result.set(pick.slot, pick.locked);
    }
  }

  // 2. Everyone else: try every way of giving them distinct free lanes (at most 5! = 120).
  const free = ordered.filter((p) => !result.has(p.slot));
  const freeRoles = ROLES.filter((r) => !claimed.has(r));
  let best: Role[] | null = null;
  let bestScore = -Infinity;

  const current: Role[] = [];
  const used = new Set<Role>();
  const visit = (score: number) => {
    if (current.length === free.length) {
      if (best === null || score > bestScore + EPSILON || (score > bestScore - EPSILON && earlier(current, best))) {
        best = [...current];
        bestScore = score;
      }
      return;
    }
    const pick = free[current.length];
    for (const role of freeRoles) {
      if (used.has(role)) continue;
      used.add(role);
      current.push(role);
      visit(score + logShare(weights.get(pick.championId), role));
      current.pop();
      used.delete(role);
    }
  };
  visit(0);

  // Tie-break: read the lanes in pick order; the earliest in top, jungle, mid, bottom,
  // support wins. With no data at all this hands out the lanes in the order picked.
  (best as Role[] | null)?.forEach((role, i) => result.set(free[i].slot, role));
  return result;
}

function earlier(a: readonly Role[], b: readonly Role[]): boolean {
  for (let i = 0; i < a.length; i++) {
    const diff = ROLES.indexOf(a[i]) - ROLES.indexOf(b[i]);
    if (diff !== 0) return diff < 0;
  }
  return false;
}

/**
 * The lanes to show and to send to the engine: manual locks from `state.roles`, the rest
 * solved automatically. Index = pick slot; slots with no champion yet stay null.
 */
export function effectiveRoles(
  state: DraftState,
  weights: ReadonlyMap<number, RoleWeights>,
): Record<Side, (Role | null)[]> {
  const solveSide = (side: Side): (Role | null)[] => {
    const picks = picksOf(state, side);
    const solved = solveRoles(
      picks
        .filter((p) => p.championId !== null)
        .map((p) => ({ slot: p.slot, championId: p.championId as number, locked: p.role })),
      weights,
    );
    return picks.map((p) => solved.get(p.slot) ?? null);
  };
  return { blue: solveSide("blue"), red: solveSide("red") };
}
