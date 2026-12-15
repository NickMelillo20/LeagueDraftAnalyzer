/**
 * Pure helpers for the win-probability feature: turning a finished draft into an engine
 * request, validating requests that arrive at our route handler, and wording the model's
 * track record honestly. No React, no fetching, no modelling: the prediction itself is
 * computed by the engine.
 */

import { ROLES, picksOf } from "@/lib/draft";
import type { DraftState, Role, Side } from "@/lib/draft";
import type { components } from "@/types/api";

// ---- Shapes of the engine's POST /predict ------------------------------------
// Generated from the engine's OpenAPI schema (`npm run gen:api`), never hand-written.

export type PredictRequest = components["schemas"]["PredictRequest"];
export type PredictResponse = components["schemas"]["PredictResponse"];
export type LaneChampions = components["schemas"]["LaneChampions"];
export type ModelInfo = components["schemas"]["ModelInfo"];
export type PredictFactor = components["schemas"]["PredictFactor"];

// ---- Building the request ----------------------------------------------------

/** One side's five champions by lane, or null unless all five lanes are filled. */
function laneChampions(state: DraftState, side: Side): LaneChampions | null {
  const byRole = new Map<Role, number>();
  for (const pick of picksOf(state, side)) {
    if (pick.championId === null || pick.role === null) return null;
    byRole.set(pick.role, pick.championId);
  }
  // Five picks with five different lanes: the draft state already forbids repeats,
  // but this keeps the request correct even if that ever changes.
  if (byRole.size !== ROLES.length) return null;
  return Object.fromEntries(ROLES.map((role) => [role, byRole.get(role) as number])) as LaneChampions;
}

/**
 * The request for the engine, or null while the draft is not ready: both teams need
 * all five picks made and each pick given a different lane.
 */
export function buildPredictRequest(state: DraftState): PredictRequest | null {
  const blue = laneChampions(state, "blue");
  const red = laneChampions(state, "red");
  if (!blue || !red) return null;
  return { blue, red };
}

export function isReadyToPredict(state: DraftState): boolean {
  return buildPredictRequest(state) !== null;
}

// ---- Validating an incoming request (used by the route handler) --------------

const isObject = (v: unknown): v is Record<string, unknown> =>
  typeof v === "object" && v !== null && !Array.isArray(v);
const isId = (v: unknown): v is number => Number.isInteger(v) && (v as number) > 0;

function parseLanes(value: unknown): LaneChampions | null {
  if (!isObject(value)) return null;
  const lanes: Partial<LaneChampions> = {};
  for (const role of ROLES) {
    const id = value[role];
    if (!isId(id)) return null;
    lanes[role] = id;
  }
  return lanes as LaneChampions;
}

/**
 * Checks the shape of an untrusted JSON body and returns a clean request, or null.
 * Deliberately minimal: the engine validates the draft's meaning (e.g. it rejects a
 * champion that appears twice); this only keeps malformed input from being forwarded.
 */
export function parsePredictRequest(body: unknown): PredictRequest | null {
  if (!isObject(body)) return null;
  const blue = parseLanes(body.blue);
  const red = parseLanes(body.red);
  if (!blue || !red) return null;
  // Both teams must name ten different champions: a repeat can never be a real draft.
  const ids = [...Object.values(blue), ...Object.values(red)];
  if (new Set(ids).size !== ids.length) return null;
  return { blue, red };
}

// ---- Formatting ----------------------------------------------------------------

/** A 0-1 probability as a percentage with one decimal, e.g. "54.3%". */
export function formatPercent(probability: number): string {
  return `${(probability * 100).toFixed(1)}%`;
}

/** Signed percentage points, e.g. "+2.1" or "-0.8". Zero (and values that round to it) is unsigned. */
export function formatPoints(points: number): string {
  const text = points.toFixed(1);
  if (text === "0.0" || text === "-0.0") return "0.0";
  return points > 0 ? `+${text}` : text;
}

const COUNT = new Intl.NumberFormat("en-US");

export function formatCount(n: number): string {
  return COUNT.format(n);
}

// ---- Being honest about the model ------------------------------------------------

/**
 * The model's track record on games it never trained on, in one plain sentence.
 * Always includes the uncertainty range: a number without it overstates what we know.
 */
export function describeAccuracy(model: ModelInfo): string {
  return (
    `On ${formatCount(model.test_matches)} games it had never seen, the model was right ` +
    `${formatPercent(model.test_accuracy)} of the time ` +
    `(95% range ${formatPercent(model.test_accuracy_ci_low)}–${formatPercent(model.test_accuracy_ci_high)}).`
  );
}

/**
 * A cautious one-sentence verdict. It never claims more than the numbers support:
 * "better than chance" needs the whole range above 50%, and "useful" needs to beat
 * the simple baseline (the team with the stronger champions on paper wins).
 */
export function verdict(model: ModelInfo): string {
  if (model.test_accuracy_ci_low <= 0.5) {
    return "Not yet clearly better than chance: the range includes 50%, so more games are needed to tell.";
  }
  if (model.test_accuracy <= model.baseline_accuracy) {
    return "Better than chance, but it does not beat the simple baseline of picking the team with the stronger champions on paper.";
  }
  return "Clearly better than chance and ahead of the simple baseline, but still far from certain: a draft is only one part of a game.";
}
