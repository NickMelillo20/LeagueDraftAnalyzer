import { afterEach, describe, expect, it, vi } from "vitest";

import { POST } from "@/app/api/predict/route";

const lanes = (start: number) => ({
  top: start,
  jungle: start + 1,
  middle: start + 2,
  bottom: start + 3,
  support: start + 4,
});
const VALID = { blue: lanes(1), red: lanes(6) };

const post = (body: unknown) =>
  POST(
    new Request("http://web.test/api/predict", {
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

describe("POST /api/predict", () => {
  it("returns 400 for a body that is not JSON, without calling the engine", async () => {
    const fetchMock = stubFetch(async () => Response.json({}));

    const response = await post("{not json");

    expect(response.status).toBe(400);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("returns 400 for a malformed request, without calling the engine", async () => {
    const fetchMock = stubFetch(async () => Response.json({}));

    const response = await post({ blue: lanes(1) });

    expect(response.status).toBe(400);
    expect(await response.json()).toHaveProperty("error");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("returns 400 when a champion repeats across the teams", async () => {
    const fetchMock = stubFetch(async () => Response.json({}));

    const response = await post({ blue: lanes(1), red: lanes(5) });

    expect(response.status).toBe(400);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("forwards a valid request to the engine and returns its answer", async () => {
    const engineAnswer = {
      available: true,
      message: null,
      blue_win_probability: 0.54,
      red_win_probability: 0.46,
      model: null,
      factors: [],
      warnings: [],
    };
    const fetchMock = stubFetch(async () => Response.json(engineAnswer));

    const response = await post(VALID);

    expect(response.status).toBe(200);
    expect(await response.json()).toEqual(engineAnswer);
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toMatch(/\/predict$/);
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body as string)).toEqual(VALID);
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
