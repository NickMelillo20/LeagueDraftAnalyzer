import { describe, expect, it, vi } from "vitest";

import { getChampions, getEngineStatus } from "@/lib/engine";

import { SAMPLE_CHAMPIONS } from "./fixtures/champions";

const BASE = "http://engine.test";

function fakeFetch(response: Response | Error) {
  return vi.fn(async () => {
    if (response instanceof Error) throw response;
    return response;
  }) as unknown as typeof fetch;
}

describe("getEngineStatus", () => {
  it("returns the health payload when the engine answers", async () => {
    const fetchImpl = fakeFetch(Response.json({ status: "ok", database: "ok" }));

    const status = await getEngineStatus(BASE, fetchImpl);

    expect(status).toEqual({ reachable: true, health: { status: "ok", database: "ok" } });
    expect(fetchImpl).toHaveBeenCalledWith(`${BASE}/health`, expect.any(Object));
  });

  it("reports a 5xx as an engine error, likely the database", async () => {
    const status = await getEngineStatus(BASE, fakeFetch(new Response(null, { status: 500 })));

    expect(status).toMatchObject({
      reachable: false,
      failure: { kind: "server_error", status: 500 },
      reason: "Engine error (is the database running?)",
    });
  });

  it("distinguishes a timeout from the engine being down", async () => {
    const timeout = new DOMException("The operation timed out.", "TimeoutError");

    const status = await getEngineStatus(BASE, fakeFetch(timeout));

    expect(status).toMatchObject({ reachable: false, reason: "Engine timed out" });
  });

  it("never throws when the engine is down", async () => {
    const status = await getEngineStatus(BASE, fakeFetch(new TypeError("fetch failed")));

    expect(status).toMatchObject({
      reachable: false,
      failure: { kind: "offline" },
      reason: "Engine is not running",
    });
  });
});

describe("getChampions", () => {
  it("returns the champion list when the engine answers", async () => {
    const payload = { patch: "15.24.1", champions: SAMPLE_CHAMPIONS };
    const fetchImpl = fakeFetch(Response.json(payload));

    const result = await getChampions(BASE, fetchImpl);

    expect(result).toEqual({ ok: true, data: payload });
    expect(fetchImpl).toHaveBeenCalledWith(`${BASE}/champions`, expect.any(Object));
  });

  it("passes through an empty list before the first sync", async () => {
    const result = await getChampions(BASE, fakeFetch(Response.json({ patch: null, champions: [] })));

    expect(result).toEqual({ ok: true, data: { patch: null, champions: [] } });
  });

  it("reports a 5xx as a server error", async () => {
    const result = await getChampions(BASE, fakeFetch(new Response(null, { status: 503 })));

    expect(result).toEqual({
      ok: false,
      failure: { kind: "server_error", status: 503, reason: "Engine error (is the database running?)" },
    });
  });

  it("reports other HTTP errors with their status", async () => {
    const result = await getChampions(BASE, fakeFetch(new Response(null, { status: 404 })));

    expect(result).toEqual({
      ok: false,
      failure: { kind: "http_error", status: 404, reason: "Engine responded with HTTP 404" },
    });
  });

  it("reports an unreadable body separately from the engine being down", async () => {
    const result = await getChampions(BASE, fakeFetch(new Response("<html>oops</html>")));

    expect(result).toEqual({
      ok: false,
      failure: { kind: "bad_response", reason: "Engine sent an unreadable response" },
    });
  });

  it("reports a timeout", async () => {
    const timeout = new DOMException("The operation timed out.", "TimeoutError");

    expect(await getChampions(BASE, fakeFetch(timeout))).toEqual({
      ok: false,
      failure: { kind: "timeout", reason: "Engine timed out" },
    });
  });

  it("reports the engine being down", async () => {
    expect(await getChampions(BASE, fakeFetch(new TypeError("fetch failed")))).toEqual({
      ok: false,
      failure: { kind: "offline", reason: "Engine is not running" },
    });
  });
});
