import { type EngineFailure, getLaneMatchups } from "@/lib/engine";
import { parseLaneRequest } from "@/lib/lanes";

/**
 * The browser calls this route; this route calls the engine, so ENGINE_URL stays on the
 * server and bad input is stopped here.
 */
export async function POST(request: Request): Promise<Response> {
  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return Response.json({ error: "Request body must be valid JSON" }, { status: 400 });
  }

  const parsed = parseLaneRequest(body);
  if (!parsed) return Response.json({ error: "Invalid lane request" }, { status: 400 });

  const result = await getLaneMatchups(parsed);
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
