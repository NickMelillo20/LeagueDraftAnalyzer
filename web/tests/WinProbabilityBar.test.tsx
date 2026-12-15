// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { WinProbabilityBar } from "@/components/draft/WinProbabilityBar";
import { ROLES, draftReducer, initialDraftState } from "@/lib/draft";
import type { DraftAction, DraftState } from "@/lib/draft";
import type { ModelInfo, PredictResponse } from "@/lib/predict";

function play(...actions: DraftAction[]): DraftState {
  return actions.reduce(draftReducer, initialDraftState());
}
const select = (championId: number): DraftAction => ({ type: "select", championId });

// Ten picks, then a lane for every pick.
const tenPicks = Array.from({ length: 10 }, (_, i) => select(i + 11));
const lanes: DraftAction[] = (["blue", "red"] as const).flatMap((side) =>
  ROLES.map((role, slot) => ({ type: "assignRole", side, slot, role }) as DraftAction),
);
const READY = play(...tenPicks, ...lanes);
const NOT_READY = play(...tenPicks);

const MODEL: ModelInfo = {
  trained_at: "2026-12-14T20:00:00Z",
  serving_matches: 5000,
  train_matches: 3500,
  test_matches: 1204,
  test_accuracy: 0.543,
  test_accuracy_ci_low: 0.515,
  test_accuracy_ci_high: 0.571,
  baseline_accuracy: 0.52,
  patches: ["16.24"],
};

const RESPONSE: PredictResponse = {
  available: true,
  message: null,
  blue_win_probability: 0.543,
  red_win_probability: 0.457,
  model: MODEL,
  factors: [
    { feature: "matchup_edge_middle", label: "Mid lane matchup", points: 2.1, favors: "blue", detail: "56.0% for Blue's Mid in this matchup (60 games)" },
    { feature: "role_edge_top", label: "Top lane champions", points: -1.3, favors: "red", detail: "Red's Top wins more often" },
  ],
  warnings: ["Model trained on a small sample"],
};

let fetchMock: ReturnType<typeof vi.fn>;

beforeEach(() => {
  vi.useFakeTimers();
  fetchMock = vi.fn(async () => Response.json(RESPONSE));
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

/** Opens the "Why?" popover that holds the factors, warnings and track record. */
const openDetails = () =>
  act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Why?" }));
  });

/** Moves the fake clock past the debounce and lets the fetch promise chain settle. */
const flush = (ms = 300) =>
  act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });

describe("WinProbabilityBar", () => {
  it("shows a quiet hint and makes no request until the draft is ready", async () => {
    render(<WinProbabilityBar state={NOT_READY} />);
    await flush(1000);

    expect(
      screen.getByText("Assign all five lanes on both teams to see the predicted win chance"),
    ).toBeDefined();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("renders both probabilities, with an accessible text alternative for the bar", async () => {
    render(<WinProbabilityBar state={READY} />);
    await flush();

    expect(screen.getByText("54.3%")).toBeDefined();
    expect(screen.getByText("45.7%")).toBeDefined();
    const bar = screen.getByRole("img");
    expect(bar.getAttribute("aria-label")).toBe("Predicted win chance: Blue 54.3%, Red 45.7%");
  });

  it("sends the lane map to the route", async () => {
    render(<WinProbabilityBar state={READY} />);
    await flush();

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0][0]).toBe("/api/predict");
    const body = JSON.parse((fetchMock.mock.calls[0][1] as RequestInit).body as string);
    expect(body).toEqual({
      blue: { top: 11, jungle: 14, middle: 15, bottom: 18, support: 19 },
      red: { top: 12, jungle: 13, middle: 16, bottom: 17, support: 20 },
    });
  });

  it("lists the factors with signed point shifts and the side they favor", async () => {
    render(<WinProbabilityBar state={READY} />);
    await flush();
    await openDetails();

    expect(screen.getByText("Mid lane matchup")).toBeDefined();
    expect(screen.getByText("+2.1 pts")).toBeDefined();
    expect(screen.getByText("-1.3 pts")).toBeDefined();
    expect(screen.getByText("Top lane champions")).toBeDefined();
    const items = screen.getAllByRole("listitem");
    expect(items.some((li) => li.textContent?.includes("Blue") && li.textContent.includes("Mid lane matchup"))).toBe(true);
    expect(items.some((li) => li.textContent?.includes("Red") && li.textContent.includes("Top lane champions"))).toBe(true);
  });

  it("shows the model's honest track record, verdict and baseline", async () => {
    render(<WinProbabilityBar state={READY} />);
    await flush();
    await openDetails();

    expect(screen.getByText(/On 1,204 games it had never seen/)).toBeDefined();
    expect(screen.getByText(/95% range 51\.5%–57\.1%/)).toBeDefined();
    expect(screen.getByText(/clearly better than chance/i)).toBeDefined();
    expect(screen.getByText(/right 52\.0% of the time on the same games/)).toBeDefined();
    expect(screen.getByText(/trained on 5,000 ranked games/)).toBeDefined();
  });

  it("does not overstate a model whose range includes 50%", async () => {
    fetchMock.mockImplementation(async () =>
      Response.json({ ...RESPONSE, model: { ...MODEL, test_accuracy_ci_low: 0.48 } }),
    );
    render(<WinProbabilityBar state={READY} />);
    await flush();

    // The caveat sits right next to the number, without opening anything...
    expect(screen.getAllByText(/not yet clearly better than chance/i)).toHaveLength(1);
    // ...and the full verdict is in the details too.
    await openDetails();
    expect(screen.getAllByText(/not yet clearly better than chance/i).length).toBeGreaterThan(1);
  });

  it("shows the engine's warnings", async () => {
    render(<WinProbabilityBar state={READY} />);
    await flush();
    await openDetails();

    expect(screen.getByText("Model trained on a small sample")).toBeDefined();
  });

  it("shows 'No model yet' with the engine's message when no model is available", async () => {
    fetchMock.mockImplementation(async () =>
      Response.json({
        available: false,
        message: "Train a model first: python -m engine.predict train",
        blue_win_probability: null,
        red_win_probability: null,
        model: null,
        factors: [],
        warnings: [],
      } satisfies PredictResponse),
    );
    render(<WinProbabilityBar state={READY} />);
    await flush();

    expect(screen.getByText("No model yet")).toBeDefined();
    expect(screen.getByText("Train a model first: python -m engine.predict train")).toBeDefined();
    expect(screen.queryByRole("img")).toBeNull();
  });

  it("shows a loading message before the first answer", async () => {
    fetchMock.mockImplementation(() => new Promise<Response>(() => {}));
    render(<WinProbabilityBar state={READY} />);
    await flush();

    expect(screen.getByText("Calculating win chance…")).toBeDefined();
  });

  it("shows the route's error message when the request fails", async () => {
    fetchMock.mockImplementation(async () => Response.json({ error: "Engine is not running" }, { status: 503 }));
    render(<WinProbabilityBar state={READY} />);
    await flush();

    expect(screen.getByText("Win prediction unavailable: Engine is not running")).toBeDefined();
  });

  it("falls back to the HTTP status when the error body is unreadable", async () => {
    fetchMock.mockImplementation(async () => new Response("oops", { status: 502 }));
    render(<WinProbabilityBar state={READY} />);
    await flush();

    expect(screen.getByText("Win prediction unavailable: HTTP 502")).toBeDefined();
  });

  it("waits for the debounce before calling the route", async () => {
    render(<WinProbabilityBar state={READY} />);

    await flush(299);
    expect(fetchMock).not.toHaveBeenCalled();
    await flush(1);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("sends only the latest draft when it changes quickly", async () => {
    const swapped = play(...tenPicks, ...lanes, { type: "assignRole", side: "blue", slot: 0, role: null });
    const { rerender } = render(<WinProbabilityBar state={READY} />);
    await flush(100);
    rerender(<WinProbabilityBar state={swapped} />); // not ready any more
    await flush(100);
    rerender(<WinProbabilityBar state={READY} />);
    await flush(300);

    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("aborts the in-flight request when the draft changes", async () => {
    const signals: AbortSignal[] = [];
    fetchMock.mockImplementation(async (_url: string, init: RequestInit) => {
      signals.push(init.signal as AbortSignal);
      return new Promise<Response>(() => {}); // never answers
    });
    const { rerender } = render(<WinProbabilityBar state={READY} />);
    await flush();
    expect(signals).toHaveLength(1);
    expect(signals[0].aborted).toBe(false);

    rerender(<WinProbabilityBar state={NOT_READY} />);

    expect(signals[0].aborted).toBe(true);
    expect(
      screen.getByText("Assign all five lanes on both teams to see the predicted win chance"),
    ).toBeDefined();
  });

  it("ignores an answer that arrives after it was aborted", async () => {
    let resolveFirst: (r: Response) => void = () => {};
    fetchMock.mockImplementationOnce(
      () => new Promise<Response>((resolve) => { resolveFirst = resolve; }),
    );
    const { rerender } = render(<WinProbabilityBar state={READY} />);
    await flush();

    rerender(<WinProbabilityBar state={NOT_READY} />);
    await act(async () => {
      resolveFirst(Response.json(RESPONSE));
      await vi.advanceTimersByTimeAsync(0);
    });

    expect(screen.queryByText("54.3%")).toBeNull();
  });
  it("keeps the details closed until asked, and shows a short accuracy chip", async () => {
    render(<WinProbabilityBar state={READY} />);
    await flush();

    expect(screen.queryByRole("region", { name: "Win chance details" })).toBeNull();
    expect(screen.queryByText("Mid lane matchup")).toBeNull();
    expect(screen.getByText(/tested 54\.3% \(±3\)/)).toBeDefined();
    // This model's range (51.5%-57.1%) clears 50% and beats the baseline: no amber caveat.
    expect(screen.queryByText(/not yet clearly better than chance/i)).toBeNull();
    expect(screen.queryByText(/no better than the simple baseline/i)).toBeNull();
    const button = screen.getByRole("button", { name: "Why?" });
    expect(button.getAttribute("aria-expanded")).toBe("false");
  });

  it("opens the details with the button and closes them with Escape", async () => {
    render(<WinProbabilityBar state={READY} />);
    await flush();
    await openDetails();

    const button = screen.getByRole("button", { name: "Why?" });
    expect(button.getAttribute("aria-expanded")).toBe("true");
    const region = screen.getByRole("region", { name: "Win chance details" });
    expect(button.getAttribute("aria-controls")).toBe(region.id);

    await act(async () => {
      fireEvent.keyDown(document, { key: "Escape" });
    });
    expect(screen.queryByRole("region", { name: "Win chance details" })).toBeNull();
    expect(button.getAttribute("aria-expanded")).toBe("false");
  });

  it("closes the details when clicking outside", async () => {
    render(<WinProbabilityBar state={READY} />);
    await flush();
    await openDetails();
    expect(screen.getByRole("region", { name: "Win chance details" })).toBeDefined();

    await act(async () => {
      fireEvent.mouseDown(document.body);
    });
    expect(screen.queryByRole("region", { name: "Win chance details" })).toBeNull();
  });

  it("keeps the warning about a baseline it does not beat next to the number", async () => {
    fetchMock.mockImplementation(async () =>
      Response.json({ ...RESPONSE, model: { ...MODEL, baseline_accuracy: 0.56 } }),
    );
    render(<WinProbabilityBar state={READY} />);
    await flush();

    expect(screen.getByText(/no better than the simple baseline/i)).toBeDefined();
  });

  it("uses the same fixed strip height in every state, so the layout never jumps", async () => {
    const strip = () => screen.getByLabelText("Win probability").querySelector("[aria-live]");

    const { rerender } = render(<WinProbabilityBar state={NOT_READY} />);
    expect(strip()?.className).toContain("h-14");

    fetchMock.mockImplementation(() => new Promise<Response>(() => {}));
    rerender(<WinProbabilityBar state={READY} />);
    await flush();
    expect(strip()?.className).toContain("h-14"); // loading

    fetchMock.mockImplementation(async () => Response.json(RESPONSE));
    rerender(<WinProbabilityBar state={NOT_READY} />);
    rerender(<WinProbabilityBar state={READY} />);
    await flush();
    expect(strip()?.className).toContain("h-14"); // result

    fetchMock.mockImplementation(async () => Response.json({ error: "x" }, { status: 503 }));
    rerender(<WinProbabilityBar state={NOT_READY} />);
    rerender(<WinProbabilityBar state={READY} />);
    await flush();
    expect(strip()?.className).toContain("h-14"); // error
  });
});
