import { afterEach, describe, expect, it, vi } from "vitest";

import { POST } from "@/app/api/recommend/route";

const VALID = {
  side: "blue",
  role: "top",
  blue: { picks: [], bans: [] },
  red: { picks: [], bans: [] },
};

const post = (body: unknown) =>
  POST(
    new Request("http://web.test/api/recommend", {
      method: "POST",
      body: typeof body === "string" ? body : JSON.stringify(body),
    }),
  );

afterEach(() => vi.unstubAllGlobals());

const stubFetch = (impl: () => Promise<Response>) => {
  const fetchMock = vi.fn(impl);
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
};

describe("POST /api/recommend", () => {
  it("returns 400 for a body that is not JSON, without calling the engine", async () => {
    const fetchMock = stubFetch(async () => Response.json({}));

    const response = await post("{not json");

    expect(response.status).toBe(400);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("returns 400 for a malformed request, without calling the engine", async () => {
    const fetchMock = stubFetch(async () => Response.json({}));

    const response = await post({ ...VALID, side: "green" });

    expect(response.status).toBe(400);
    expect(await response.json()).toHaveProperty("error");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("forwards a valid request to the engine and returns its answer", async () => {
    const engineAnswer = { patch: "15.24", side: "blue", role: "top", candidates: [], avoid: [], warnings: [] };
    const fetchMock = stubFetch(async () => Response.json(engineAnswer));

    const response = await post(VALID);

    expect(response.status).toBe(200);
    expect(await response.json()).toEqual(engineAnswer);
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toMatch(/\/recommend$/);
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body as string)).toMatchObject({ side: "blue", role: "top" });
  });

  it("maps an unreachable engine to 503", async () => {
    stubFetch(async () => {
      throw new TypeError("fetch failed");
    });

    const response = await post(VALID);

    expect(response.status).toBe(503);
    expect(await response.json()).toEqual({ error: "Engine is not running" });
  });

  it("maps an engine timeout to 504", async () => {
    stubFetch(async () => {
      throw Object.assign(new Error("timed out"), { name: "TimeoutError" });
    });

    expect((await post(VALID)).status).toBe(504);
  });

  it("maps an engine 5xx or unreadable answer to 502", async () => {
    stubFetch(async () => new Response(null, { status: 500 }));
    expect((await post(VALID)).status).toBe(502);

    stubFetch(async () => new Response("not json", { status: 200 }));
    expect((await post(VALID)).status).toBe(502);
  });
});
