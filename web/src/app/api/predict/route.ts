import { type EngineFailure, getPrediction } from "@/lib/engine";
import { parsePredictRequest } from "@/lib/predict";

/**
 * The browser calls this route; this route calls the engine. That keeps ENGINE_URL on
 * the server (it is never sent to the browser) and gives us one place to validate input.
 */
export async function POST(request: Request): Promise<Response> {
  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return Response.json({ error: "Request body must be valid JSON" }, { status: 400 });
  }

  const parsed = parsePredictRequest(body);
  if (!parsed) {
    return Response.json({ error: "Invalid prediction request" }, { status: 400 });
  }

  const result = await getPrediction(parsed);
  if (result.ok) return Response.json(result.data);
  return Response.json({ error: result.failure.reason }, { status: statusFor(result.failure) });
}

/** Engine down or slow -> 503/504; the engine answering badly -> 502. */
function statusFor(failure: EngineFailure): number {
  switch (failure.kind) {
    case "offline":
      return 503;
    case "timeout":
      return 504;
    default:
      return 502;
  }
}
