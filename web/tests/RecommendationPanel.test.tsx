// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { RecommendationPanel } from "@/components/draft/RecommendationPanel";
import { draftReducer, initialDraftState } from "@/lib/draft";
import type { DraftAction } from "@/lib/draft";
import type { Champion } from "@/lib/engine";
import type { Candidate, RecommendResponse } from "@/lib/recommend";

vi.mock("next/image", () => ({
  default: ({ src, alt }: { src: string; alt: string }) => (
    // eslint-disable-next-line @next/next/no-img-element
    <img src={src} alt={alt} />
  ),
}));

const CHAMPS: Champion[] = [1, 2, 3, 4].map((id) => ({
  id,
  slug: `Champ${id}`,
  name: `Champ ${id}`,
  title: "the Test",
  tags: ["Fighter"],
  image_url: `https://example.test/${id}.png`,
  role_games: {},
}));

const candidate = (id: number, overrides: Partial<Candidate> = {}): Candidate => ({
  champion_id: id,
  score: 3.2,
  win_rate: 0.541,
  games: 120,
  summary: `Champ ${id} is strong here`,
  factors: [
    { kind: "role", label: "Top win rate", value: 0.54, games: 120, edge: 4, low_data: false, detail: "54% over 120 games" },
    { kind: "matchup", label: "vs Champ 4", value: 0.6, games: 6, edge: 10, low_data: true, detail: "only 6 games" },
  ],
  ...overrides,
});

const RESPONSE: RecommendResponse = {
  patch: "15.24",
  side: "blue",
  role: "top",
  candidates: [candidate(1), candidate(2, { score: -1.4 })],
  avoid: [candidate(3, { score: -6.1, summary: "Champ 3 loses this lane" })],
  warnings: ["Only 40 matches on this patch"],
};

const playActions = (...actions: DraftAction[]) => actions.reduce(draftReducer, initialDraftState());
const select = (championId: number): DraftAction => ({ type: "select", championId });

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

/** Moves the fake clock past the debounce and lets the fetch promise chain settle. */
const flush = (ms = 300) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });

const sentBody = (call = 0) => JSON.parse((fetchMock.mock.calls[call][1] as RequestInit).body as string);

describe("RecommendationPanel", () => {
  it("shows compact cards with score, win rate, games and a low-data badge", async () => {
    render(<RecommendationPanel champions={CHAMPS} state={initialDraftState()} onPick={vi.fn()} />);
    await flush();

    expect(screen.getByText("Champ 1")).toBeDefined();
    expect(screen.getByText("+3.2")).toBeDefined();
    expect(screen.getAllByText(/54\.1% · 120g/).length).toBeGreaterThan(0);
    expect(screen.getAllByText("low data").length).toBeGreaterThan(0);
    expect(screen.getByText("Only 40 matches on this patch")).toBeDefined();
    // The long explanation stays out of the strip until asked for.
    expect(screen.queryByText("Champ 1 is strong here")).toBeNull();
  });

  it("opens the explanation in a popover from the info button, and closes it on Escape", async () => {
    render(<RecommendationPanel champions={CHAMPS} state={initialDraftState()} onPick={vi.fn()} />);
    await flush();

    const info = screen.getByRole("button", { name: "Why Champ 1?" });
    expect(info.getAttribute("aria-expanded")).toBe("false");
    fireEvent.click(info);
    expect(info.getAttribute("aria-expanded")).toBe("true");
    expect(screen.getByText("Champ 1 is strong here")).toBeDefined();
    expect(screen.getByText(/Top win rate/)).toBeDefined();

    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByText("Champ 1 is strong here")).toBeNull();
  });

  it("closes the popover on a click outside the strip, and a second click on the button toggles it", async () => {
    render(
      <div>
        <RecommendationPanel champions={CHAMPS} state={initialDraftState()} onPick={vi.fn()} />
        <p>outside</p>
      </div>,
    );
    await flush();

    const info = screen.getByRole("button", { name: "Why Champ 1?" });
    fireEvent.click(info);
    fireEvent.click(info);
    expect(screen.queryByText("Champ 1 is strong here")).toBeNull();

    fireEvent.click(info);
    expect(screen.getByText("Champ 1 is strong here")).toBeDefined();
    fireEvent.mouseDown(screen.getByText("outside"));
    expect(screen.queryByText("Champ 1 is strong here")).toBeNull();
  });

  it("previews the explanation when a card is hovered or focused", async () => {
    render(<RecommendationPanel champions={CHAMPS} state={initialDraftState()} onPick={vi.fn()} />);
    await flush();

    const card = screen.getByRole("button", { name: /^Champ 1,/ });
    fireEvent.mouseEnter(card.parentElement as HTMLElement);
    expect(screen.getByText("Champ 1 is strong here")).toBeDefined();
    fireEvent.mouseLeave(card.parentElement as HTMLElement);
    expect(screen.queryByText("Champ 1 is strong here")).toBeNull();

    fireEvent.focus(card);
    expect(screen.getByText("Champ 1 is strong here")).toBeDefined();
    fireEvent.blur(card);
    expect(screen.queryByText("Champ 1 is strong here")).toBeNull();
  });

  it("lists champions to avoid in a popover behind 'Why not these?'", async () => {
    render(<RecommendationPanel champions={CHAMPS} state={initialDraftState()} onPick={vi.fn()} />);
    await flush();

    expect(screen.queryByText("Champ 3 loses this lane")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Why not these?" }));
    expect(screen.getByText("Champ 3 loses this lane")).toBeDefined();
  });

  it("shows every warning in a popover while the strip keeps a single truncated line", async () => {
    fetchMock.mockImplementation(async () =>
      Response.json({ ...RESPONSE, warnings: ["First warning", "Second warning"] }),
    );
    render(<RecommendationPanel champions={CHAMPS} state={initialDraftState()} onPick={vi.fn()} />);
    await flush();

    expect(screen.getByText("First warning")).toBeDefined();
    expect(screen.queryByText("Second warning")).toBeNull();
    expect(screen.getByText("+1")).toBeDefined();
    fireEvent.click(screen.getByRole("button", { name: /First warning/ }));
    expect(screen.getByText("Second warning")).toBeDefined();
  });

  it("waits for the debounce before calling the route", async () => {
    render(<RecommendationPanel champions={CHAMPS} state={initialDraftState()} onPick={vi.fn()} />);

    await flush(299);
    expect(fetchMock).not.toHaveBeenCalled();
    await flush(1);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0][0]).toBe("/api/recommend");
  });

  it("sends only the latest draft when it changes quickly", async () => {
    const { rerender } = render(
      <RecommendationPanel champions={CHAMPS} state={initialDraftState()} onPick={vi.fn()} />,
    );
    await flush(100);
    rerender(<RecommendationPanel champions={CHAMPS} state={playActions(select(1))} onPick={vi.fn()} />);
    await flush(100);
    rerender(<RecommendationPanel champions={CHAMPS} state={playActions(select(1), select(2))} onPick={vi.fn()} />);
    await flush(300);

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(sentBody().blue.picks).toEqual([{ champion_id: 1, role: null }]);
    expect(sentBody().red.picks).toEqual([{ champion_id: 2, role: null }]);
  });

  it("aborts the in-flight request when the draft changes", async () => {
    const signals: AbortSignal[] = [];
    fetchMock.mockImplementation(async (_url: string, init: RequestInit) => {
      signals.push(init.signal as AbortSignal);
      return new Promise<Response>(() => {}); // never answers
    });
    const { rerender } = render(
      <RecommendationPanel champions={CHAMPS} state={initialDraftState()} onPick={vi.fn()} />,
    );
    await flush();
    expect(signals).toHaveLength(1);
    expect(signals[0].aborted).toBe(false);

    rerender(<RecommendationPanel champions={CHAMPS} state={playActions(select(1))} onPick={vi.fn()} />);

    expect(signals[0].aborted).toBe(true);
  });

  it("shows a loading message, then an error with the engine's message", async () => {
    fetchMock.mockImplementation(async () =>
      Response.json({ error: "Engine is not running" }, { status: 503 }),
    );
    render(<RecommendationPanel champions={CHAMPS} state={initialDraftState()} onPick={vi.fn()} />);

    expect(screen.getByText("Recommendations will appear here.")).toBeDefined();
    await flush();

    expect(screen.getByText("Recommendations unavailable: Engine is not running")).toBeDefined();
  });

  it("shows a loading message while the request is pending", async () => {
    fetchMock.mockImplementation(() => new Promise<Response>(() => {}));
    render(<RecommendationPanel champions={CHAMPS} state={initialDraftState()} onPick={vi.fn()} />);
    await flush();

    expect(screen.getByText("Loading recommendations…")).toBeDefined();
  });

  it("changing side and lane changes the request, and Auto goes back", async () => {
    render(<RecommendationPanel champions={CHAMPS} state={initialDraftState()} onPick={vi.fn()} />);
    await flush();
    expect(sentBody(0)).toMatchObject({ side: "blue", role: "top" });
    expect(screen.getByRole("radio", { name: "Blue" }).getAttribute("aria-checked")).toBe("true");

    fireEvent.click(screen.getByRole("radio", { name: "Red" }));
    fireEvent.click(screen.getByRole("radio", { name: "Support" }));
    await flush();
    const last = fetchMock.mock.calls.length - 1;
    expect(sentBody(last)).toMatchObject({ side: "red", role: "support" });
    expect(screen.getByRole("radio", { name: "Red" }).getAttribute("aria-checked")).toBe("true");

    fireEvent.click(screen.getByRole("button", { name: "Auto" }));
    await flush();
    expect(sentBody(fetchMock.mock.calls.length - 1)).toMatchObject({ side: "blue", role: "top" });
  });

  it("keeps the strip a fixed height in every state so the layout never shifts", async () => {
    fetchMock.mockImplementation(() => new Promise<Response>(() => {}));
    const { container } = render(
      <RecommendationPanel champions={CHAMPS} state={initialDraftState()} onPick={vi.fn()} />,
    );
    const root = container.querySelector("section") as HTMLElement;
    const heightClass = (el: HTMLElement) => el.className.match(/h-\[\d+px\]/)?.[0];
    expect(heightClass(root)).toBe("h-[116px]");
    await flush(); // loading skeletons
    expect(heightClass(root)).toBe("h-[116px]");
    expect(container.querySelectorAll("li[aria-hidden]").length).toBe(5);
  });

  it("clicking a candidate picks it only when it is that side's pick", async () => {
    const pick = vi.fn();
    const { unmount } = render(
      <RecommendationPanel champions={CHAMPS} state={initialDraftState()} onPick={pick} />,
    );
    await flush();
    fireEvent.click(screen.getByRole("button", { name: /^Champ 1,/ }));
    expect(pick).toHaveBeenCalledWith(1); // blue pick 1, side defaults to blue
    unmount();

    // After blue's first pick it is red's turn, so a candidate for blue is highlight-only.
    const other = vi.fn();
    render(<RecommendationPanel champions={CHAMPS} state={playActions(select(99))} onPick={other} />);
    await flush();
    fireEvent.click(screen.getByRole("radio", { name: /blue/i }));
    await flush();
    fireEvent.click(screen.getByRole("button", { name: /^Champ 1,/ }));
    expect(other).not.toHaveBeenCalled();
  });

  it("makes no request and says so once the draft is complete", async () => {
    const full = playActions(...Array.from({ length: 10 }, (_, i) => select(i + 1)));
    render(<RecommendationPanel champions={CHAMPS} state={full} onPick={vi.fn()} />);
    await flush();

    expect(fetchMock).not.toHaveBeenCalled();
    expect(screen.getByText(/Draft complete/)).toBeDefined();
  });
});
