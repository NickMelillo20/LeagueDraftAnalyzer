/**
 * Pure helpers for the recommendation feature: turning the draft into an engine request,
 * validating requests that arrive at our route handler, and formatting numbers for display.
 * No React, no fetching, no scoring: the scoring lives in the engine.
 */

import { ROLES, SIDES, currentStep, isComplete, picksOf } from "@/lib/draft";
import type { DraftState, Role, Side } from "@/lib/draft";
import type { components } from "@/types/api";

// ---- Shapes of the engine's POST /recommend ---------------------------------
// Generated from the engine's OpenAPI schema (`npm run gen:api`), never hand-written.

export type RecommendRequest = components["schemas"]["RecommendRequest"];
export type RecommendResponse = components["schemas"]["RecommendResponse"];
export type Candidate = components["schemas"]["Candidate"];
export type Factor = components["schemas"]["Factor"];
export type TeamDraft = components["schemas"]["TeamDraft"];

// ---- Building the request ----------------------------------------------------

export const DEFAULT_LIMIT = 5;
export const MAX_LIMIT = 10;

function teamDraft(state: DraftState, side: Side): TeamDraft {
  return {
    // Only picks that have a champion; a pick without a lane is sent with role null.
    picks: picksOf(state, side)
      .filter((p) => p.championId !== null)
      .map((p) => ({ champion_id: p.championId as number, role: p.role })),
    // Bans are not part of this app, so the engine always gets an empty list.
    bans: [],
  };
}

export function buildRecommendRequest(
  state: DraftState,
  side: Side,
  role: Role,
  limit: number = DEFAULT_LIMIT,
): RecommendRequest {
  return { side, role, blue: teamDraft(state, "blue"), red: teamDraft(state, "red"), limit };
}

/** Recommendations only make sense while there is still something left to choose. */
export function canRecommend(state: DraftState): boolean {
  return !isComplete(state);
}

/**
 * Which side and lane to suggest for by default: the side that acts next (or `mySide`
 * when you told the app which team you are on) and the first lane that side has not
 * given to a champion yet. The user can override both.
 */
export function defaultTarget(
  state: DraftState,
  mySide: Side | null = null,
): { side: Side; role: Role } {
  const step = currentStep(state);
  const side: Side = mySide ?? step?.side ?? "blue";
  const used = new Set(picksOf(state, side).map((p) => p.role));
  const role = ROLES.find((r) => !used.has(r)) ?? ROLES[0];
  return { side, role };
}

// ---- Validating an incoming request (used by the route handler) --------------

const isObject = (v: unknown): v is Record<string, unknown> =>
  typeof v === "object" && v !== null && !Array.isArray(v);
const isId = (v: unknown): v is number => Number.isInteger(v) && (v as number) > 0;

function parseTeam(value: unknown): TeamDraft | null {
  if (!isObject(value) || !Array.isArray(value.picks) || !Array.isArray(value.bans)) return null;
  const picks: TeamDraft["picks"] = [];
  for (const pick of value.picks) {
    if (!isObject(pick) || !isId(pick.champion_id)) return null;
    const role = pick.role ?? null;
    if (role !== null && !ROLES.includes(role as Role)) return null;
    picks.push({ champion_id: pick.champion_id, role: role as Role | null });
  }
  if (!value.bans.every(isId)) return null;
  return { picks, bans: value.bans as number[] };
}

/**
 * Checks the shape of an untrusted JSON body and returns a clean request, or null.
 * Deliberately minimal: the engine validates the draft's meaning, this only keeps
 * malformed input from being forwarded.
 */
export function parseRecommendRequest(body: unknown): RecommendRequest | null {
  if (!isObject(body)) return null;
  if (!SIDES.includes(body.side as Side) || !ROLES.includes(body.role as Role)) return null;
  const blue = parseTeam(body.blue);
  const red = parseTeam(body.red);
  if (!blue || !red) return null;

  const request: RecommendRequest = {
    side: body.side as Side,
    role: body.role as Role,
    blue,
    red,
    limit: DEFAULT_LIMIT,
  };
  if (body.limit !== undefined) {
    // The engine accepts 1-10 results.
    if (!Number.isInteger(body.limit) || (body.limit as number) < 1 || (body.limit as number) > MAX_LIMIT) {
      return null;
    }
    request.limit = body.limit as number;
  }
  if (body.patch !== undefined && body.patch !== null) {
    if (typeof body.patch !== "string") return null;
    request.patch = body.patch;
  }
  return request;
}

// ---- Formatting ----------------------------------------------------------------

/** Percentage points over a coin flip, e.g. "+3.2" or "-1.4". */
export function formatScore(score: number): string {
  const text = score.toFixed(1);
  return score > 0 && text !== "0.0" ? `+${text}` : text;
}

/** A 0-1 rate as a percentage, e.g. "54.1%". */
export function formatWinRate(rate: number): string {
  return `${(rate * 100).toFixed(1)}%`;
}
