/**
 * Server-side client for the Python engine.
 *
 * This module only runs on the server (inside Server Components and route handlers).
 * ENGINE_URL has no NEXT_PUBLIC_ prefix, so Next.js never bundles it into browser code.
 *
 * Response types come from src/types/api.ts, which is GENERATED from the engine's
 * OpenAPI schema (`npm run gen:api`). Never hand-write these shapes: if the engine
 * changes a field, regenerating makes TypeScript flag every place that breaks.
 */

import type { LaneMatchupRequest, LaneMatchupResponse } from "@/lib/lanes";
import type { PredictRequest, PredictResponse } from "@/lib/predict";
import type { RecommendRequest, RecommendResponse } from "@/lib/recommend";
import type { components } from "@/types/api";

export type EngineHealth = components["schemas"]["HealthResponse"];
export type ChampionList = components["schemas"]["ChampionListOut"];
export type Champion = components["schemas"]["ChampionOut"];
export type DataSummary = components["schemas"]["DataSummary"];

export type EngineStatus =
  | { reachable: true; health: EngineHealth }
  | { reachable: false; failure: EngineFailure; reason: string };

/**
 * Why a request to the engine failed. The UI picks its advice from `kind`
 * ("start the engine" vs "check the database"); `reason` is the human-readable text.
 */
export type FailureKind = "offline" | "timeout" | "server_error" | "http_error" | "bad_response";
export type EngineFailure = { kind: FailureKind; reason: string; status?: number };

export type ChampionsResult =
  | { ok: true; data: ChampionList }
  | { ok: false; failure: EngineFailure };

const DEFAULT_ENGINE_URL = "http://localhost:8000";

// The engine's database connect timeout is 2s per address, and "localhost" can resolve
// to two addresses (::1, then 127.0.0.1). 5s leaves room for that, so a slow or down
// database shows up as an engine error rather than being mistaken for a dead engine.
const REQUEST_TIMEOUT_MS = 5000;

export function getEngineUrl(): string {
  return process.env.ENGINE_URL ?? DEFAULT_ENGINE_URL;
}

type JsonResult<T> = { ok: true; data: T } | { ok: false; failure: EngineFailure };

function httpFailure(status: number): EngineFailure {
  if (status >= 500) {
    return { kind: "server_error", status, reason: "Engine error (is the database running?)" };
  }
  return { kind: "http_error", status, reason: `Engine responded with HTTP ${status}` };
}

/**
 * Call a JSON endpoint on the engine (GET unless `init` says otherwise). Never throws:
 * every failure becomes a typed EngineFailure, so the UI can show helpful advice
 * instead of crashing.
 *
 * `fetchImpl` is injectable so tests can pass a fake instead of making real HTTP calls.
 */
async function requestJson<T>(
  path: string,
  baseUrl: string,
  fetchImpl: typeof fetch,
  init: RequestInit = {},
): Promise<JsonResult<T>> {
  let response: Response;
  try {
    response = await fetchImpl(`${baseUrl}${path}`, {
      ...init,
      signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
    });
  } catch (error) {
    if (error instanceof Error && error.name === "TimeoutError") {
      return { ok: false, failure: { kind: "timeout", reason: "Engine timed out" } };
    }
    return { ok: false, failure: { kind: "offline", reason: "Engine is not running" } };
  }

  if (!response.ok) {
    return { ok: false, failure: httpFailure(response.status) };
  }
  try {
    return { ok: true, data: (await response.json()) as T };
  } catch {
    return {
      ok: false,
      failure: { kind: "bad_response", reason: "Engine sent an unreadable response" },
    };
  }
}

function getJson<T>(path: string, baseUrl: string, fetchImpl: typeof fetch): Promise<JsonResult<T>> {
  return requestJson<T>(path, baseUrl, fetchImpl);
}

/** Asks the engine whether it (and its database) is up. */
export async function getEngineStatus(
  baseUrl: string = getEngineUrl(),
  fetchImpl: typeof fetch = fetch,
): Promise<EngineStatus> {
  const result = await getJson<EngineHealth>("/health", baseUrl, fetchImpl);
  return result.ok
    ? { reachable: true, health: result.data }
    : { reachable: false, failure: result.failure, reason: result.failure.reason };
}

/** The champion list for the draft board (synced from Data Dragon by the engine). */
export async function getChampions(
  baseUrl: string = getEngineUrl(),
  fetchImpl: typeof fetch = fetch,
): Promise<ChampionsResult> {
  return getJson<ChampionList>("/champions", baseUrl, fetchImpl);
}

export type DataSummaryResult =
  | { ok: true; data: DataSummary }
  | { ok: false; failure: EngineFailure };

/** How much match data every number in the app is built from. */
export async function getDataSummary(
  baseUrl: string = getEngineUrl(),
  fetchImpl: typeof fetch = fetch,
): Promise<DataSummaryResult> {
  return getJson<DataSummary>("/data-summary", baseUrl, fetchImpl);
}

export type RecommendationsResult =
  | { ok: true; data: RecommendResponse }
  | { ok: false; failure: EngineFailure };

/**
 * Asks the engine for champion recommendations for the current draft. All scoring
 * happens in the engine; the web app only forwards the draft and displays the answer.
 */
export async function getRecommendations(
  request: RecommendRequest,
  baseUrl: string = getEngineUrl(),
  fetchImpl: typeof fetch = fetch,
): Promise<RecommendationsResult> {
  return requestJson<RecommendResponse>("/recommend", baseUrl, fetchImpl, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(request),
  });
}

export type PredictionResult =
  | { ok: true; data: PredictResponse }
  | { ok: false; failure: EngineFailure };

/**
 * Asks the engine for the win probability of a finished draft. The model, its features
 * and its explanations all live in the engine; the web app only forwards and displays.
 */
export async function getPrediction(
  request: PredictRequest,
  baseUrl: string = getEngineUrl(),
  fetchImpl: typeof fetch = fetch,
): Promise<PredictionResult> {
  return requestJson<PredictResponse>("/predict", baseUrl, fetchImpl, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(request),
  });
}

export type LaneMatchupsResult =
  | { ok: true; data: LaneMatchupResponse }
  | { ok: false; failure: EngineFailure };

/** Lane-by-lane advantage of a draft in progress, from the engine's matchup statistics. */
export async function getLaneMatchups(
  request: LaneMatchupRequest,
  baseUrl: string = getEngineUrl(),
  fetchImpl: typeof fetch = fetch,
): Promise<LaneMatchupsResult> {
  return requestJson<LaneMatchupResponse>("/lane-matchups", baseUrl, fetchImpl, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(request),
  });
}
