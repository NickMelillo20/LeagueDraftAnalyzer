import { afterEach, describe, expect, it, vi } from "vitest";

import { POST } from "@/app/api/lane-matchups/route";

const post = (body: unknown) =>
  POST(
    new Request("http://web.test/api/lane-matchups", {
      method: "POST",
      body: typeof body === "string" ? body : JSON.stringify(body),
    }),
  );
const VALID = { lanes: [{ role: "top", blue_id: 1, red_id: 2 }] };

afterEach(() => vi.unstubAllGlobals());

describe("POST /api/lane-matchups", () => {
  it("returns 400 for bad JSON or a bad request, without calling the engine", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    expect((await post("{nope")).status).toBe(400);
    expect((await post({ lanes: [{ role: "x", blue_id: 1, red_id: 2 }] })).status).toBe(400);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("forwards a valid request and returns the engine's answer", async () => {
    const answer = { lanes: [] };
    const fetchMock = vi.fn(async () => Response.json(answer));
    vi.stubGlobal("fetch", fetchMock);

    const response = await post(VALID);

    expect(response.status).toBe(200);
    expect(await response.json()).toEqual(answer);
    expect(String((fetchMock.mock.calls[0] as unknown[])[0])).toContain("/lane-matchups");
  });

  it("maps an offline engine to 503", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new TypeError("fetch failed"))));

    expect((await post(VALID)).status).toBe(503);
  });
});
