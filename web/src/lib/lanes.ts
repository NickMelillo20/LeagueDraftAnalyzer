/**
 * Lane matchup callouts: which lanes of the draft are going well or badly.
 *
 * Pure helpers (no React, no fetching). The numbers come from the engine's
 * POST /lane-matchups; this file builds the request, checks incoming bodies, and turns a
 * result into the words and colour the board shows.
 */

import { ROLES, picksOf } from "@/lib/draft";
import type { DraftState, Role, Side } from "@/lib/draft";
import { formatPoints } from "@/lib/predict";
import type { components } from "@/types/api";

export type LaneMatchupRequest = components["schemas"]["LaneMatchupRequest"];
export type LaneMatchupResponse = components["schemas"]["LaneMatchupResponse"];
export type LaneMatchup = components["schemas"]["LaneMatchup"];

/** Every lane where both teams already have a champion in it. */
export function buildLaneRequest(state: DraftState): LaneMatchupRequest | null {
  const blue = picksOf(state, "blue");
  const red = picksOf(state, "red");
  const lanes: LaneMatchupRequest["lanes"] = [];
  for (const role of ROLES) {
    const b = blue.find((p) => p.role === role && p.championId !== null);
    const r = red.find((p) => p.role === role && p.championId !== null);
    if (b && r) lanes.push({ role, blue_id: b.championId as number, red_id: r.championId as number });
  }
  return lanes.length > 0 ? { lanes } : null;
}

const isObject = (v: unknown): v is Record<string, unknown> =>
  typeof v === "object" && v !== null && !Array.isArray(v);
const isId = (v: unknown): v is number => Number.isInteger(v) && (v as number) > 0;

/** Checks the shape of an untrusted JSON body (used by the route handler). */
export function parseLaneRequest(body: unknown): LaneMatchupRequest | null {
  if (!isObject(body) || !Array.isArray(body.lanes) || body.lanes.length > ROLES.length) return null;
  const lanes: LaneMatchupRequest["lanes"] = [];
  for (const lane of body.lanes) {
    if (!isObject(lane) || !isId(lane.blue_id) || !isId(lane.red_id)) return null;
    if (!ROLES.includes(lane.role as Role) || lane.blue_id === lane.red_id) return null;
    lanes.push({ role: lane.role as Role, blue_id: lane.blue_id, red_id: lane.red_id });
  }
  return { lanes };
}

// ---- What to show -----------------------------------------------------------------

export type Tone = "good" | "bad" | "blue" | "red" | "even" | "none";

export interface LaneCallout {
  tone: Tone;
  /** Short word: "Strong", "Weak", "Blue ahead", "Even", "No data". */
  label: string;
  /** Signed points from the viewer's side, e.g. "+6.3"; empty when there is nothing to say. */
  points: string;
  /** "major" gets the loud treatment; "clear" a modest one; null is quiet. */
  strength: "major" | "clear" | null;
}

/**
 * How one lane reads to someone. With `viewer` set ("I am blue") the lane is Strong or
 * Weak for them; without it the lane names the team that is ahead.
 */
export function describeLane(lane: LaneMatchup, viewer: Side | null): LaneCallout {
  if (lane.level === "no_data") return { tone: "none", label: "No data", points: "", strength: null };
  if (lane.favors === null) return { tone: "even", label: "Even", points: "", strength: null };
  const strength = lane.level === "major" ? "major" : "clear";
  const size = Math.abs(lane.edge);
  if (viewer === null) {
    return {
      tone: lane.favors,
      label: `${lane.favors === "blue" ? "Blue" : "Red"} ahead`,
      points: formatPoints(size),
      strength,
    };
  }
  const mine = lane.favors === viewer;
  return {
    tone: mine ? "good" : "bad",
    label: mine ? "Strong" : "Weak",
    points: formatPoints(mine ? size : -size),
    strength,
  };
}

/** How a lane reads for one of the two champions in it (used on the pick cards). */
export function chipFor(lane: LaneMatchup, side: Side): { good: boolean; points: string; major: boolean } | null {
  if (lane.favors === null) return null;
  const size = Math.abs(lane.edge);
  const good = lane.favors === side;
  return { good, points: formatPoints(good ? size : -size), major: lane.level === "major" };
}
