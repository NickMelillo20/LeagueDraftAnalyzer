// Types for the draft board. Pure data only: no React, no fetching.
// Champions are referred to by their numeric Riot id (the same id the engine returns).

export type Side = "blue" | "red";
export type Role = "top" | "jungle" | "middle" | "bottom" | "support";

export const SIDES: readonly Side[] = ["blue", "red"];
export const ROLES: readonly Role[] = ["top", "jungle", "middle", "bottom", "support"];

/** One turn of the draft: which side picks, and into which of its five slots. */
export interface Step {
  side: Side;
  /** 0-based position among that side's picks (so it is the slot on the board). */
  slot: number;
}

export interface DraftState {
  /** Champion ids picked so far, in order. entries[i] belongs to DRAFT_ORDER[i]. */
  entries: number[];
  /**
   * Lanes the user set BY HAND (a lock). Index = pick slot (0-4). Every other lane is
   * worked out automatically by autoRoles.ts, so null here means "auto".
   */
  roles: Record<Side, (Role | null)[]>;
}

export type DraftAction =
  | { type: "select"; championId: number }
  | { type: "assignRole"; side: Side; slot: number; role: Role | null }
  | { type: "undo" }
  | { type: "reset" };
