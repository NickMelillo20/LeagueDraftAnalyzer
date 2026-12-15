// @vitest-environment jsdom
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { DraftBoard } from "@/components/draft/DraftBoard";
import type { Champion } from "@/lib/engine";

vi.mock("next/image", () => ({
  default: ({ src, alt }: { src: string; alt: string }) => (
    // eslint-disable-next-line @next/next/no-img-element
    <img src={src} alt={alt} />
  ),
}));

const fetchMock = vi.fn();
beforeEach(() => {
  // Requests never answer: these tests are about the board, not the engine.
  fetchMock.mockReset().mockImplementation(() => new Promise(() => {}));
  vi.stubGlobal("fetch", fetchMock);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

// 12 champions named "Champ 01" ... "Champ 12". Champ 05 is a typical bottom laner.
const CHAMPS: Champion[] = Array.from({ length: 12 }, (_, i) => {
  const n = String(i + 1).padStart(2, "0");
  return {
    id: i + 1,
    slug: `Champ${n}`,
    name: `Champ ${n}`,
    title: `the Test ${n}`,
    tags: ["Fighter"],
    image_url: `https://example.test/Champ${n}.png`,
    role_games: (i + 1 === 5 ? { bottom: 95, support: 5 } : {}) as Record<string, number>,
  };
});

const tile = (n: number) =>
  screen.getByRole("button", { name: new RegExp(`^Champ ${String(n).padStart(2, "0")}\\b`) });

const stepStatus = () => screen.getByRole("status", { name: "Draft step" });

const setup = () => {
  const user = userEvent.setup();
  render(<DraftBoard champions={CHAMPS} patch="15.24.1" />);
  return user;
};

/** The lane line of a pick card, e.g. "Mid auto". */
const laneText = (label: string) =>
  screen.getByLabelText(label).querySelectorAll("p")[1]?.textContent ?? "";

const laneOption = (select: string, name: string) =>
  Array.from((screen.getByLabelText(select) as HTMLSelectElement).options).find((o) =>
    o.text.startsWith(name),
  ) as HTMLOptionElement;

describe("DraftBoard", () => {
  it("starts on Blue pick 1 and shows no bans", () => {
    setup();
    expect(stepStatus().textContent).toContain("Blue pick 1");
    expect(screen.getByText("Patch 15.24.1")).toBeDefined();
    expect(screen.queryByText(/ban/i)).toBeNull();
    expect(screen.queryByRole("button", { name: /skip/i })).toBeNull();
  });

  it("fills slots in snake draft order", async () => {
    const user = setup();
    await user.click(tile(1)); // blue 1
    await user.click(tile(2)); // red 1
    await user.click(tile(3)); // red 2

    expect(screen.getByLabelText("Blue pick 1: Champ 01")).toBeDefined();
    expect(screen.getByLabelText("Red pick 1: Champ 02")).toBeDefined();
    expect(screen.getByLabelText("Red pick 2: Champ 03")).toBeDefined();
    expect(stepStatus().textContent).toContain("Blue pick 2");
  });

  it("disables a champion that is already used", async () => {
    const user = setup();
    await user.click(tile(1));

    expect((tile(1) as HTMLButtonElement).disabled).toBe(true);
    expect((tile(2) as HTMLButtonElement).disabled).toBe(false);
    await user.click(tile(1));
    expect(stepStatus().textContent).toContain("Red pick 1");
  });

  it("undoes the last pick and resets everything", async () => {
    const user = setup();
    await user.click(tile(1));
    await user.click(tile(2));

    await user.click(screen.getByRole("button", { name: "Undo" }));
    expect(screen.getByLabelText("Red pick 1: empty")).toBeDefined();
    expect((tile(2) as HTMLButtonElement).disabled).toBe(false);

    await user.click(screen.getByRole("button", { name: "Reset" }));
    expect(screen.getByLabelText("Blue pick 1: empty")).toBeDefined();
    expect(stepStatus().textContent).toContain("Blue pick 1");
    expect((screen.getByRole("button", { name: "Undo" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("shows Draft complete after all 10 picks", async () => {
    const user = setup();
    for (let n = 1; n <= 10; n++) await user.click(tile(n));

    expect(stepStatus().textContent).toBe("Draft complete");
    expect((tile(11) as HTMLButtonElement).disabled).toBe(true);
  });
});

describe("automatic lanes", () => {
  it("fills lanes by pick order with no clicks when there is no data", async () => {
    const user = setup();
    await user.click(tile(1)); // blue 1
    await user.click(tile(2)); // red 1
    await user.click(tile(3)); // red 2
    await user.click(tile(4)); // blue 2

    expect(laneText("Blue pick 1: Champ 01")).toContain("Top");
    expect(laneText("Blue pick 2: Champ 04")).toContain("Jungle");
    expect(laneText("Red pick 1: Champ 02")).toContain("Top");
    expect(laneText("Red pick 2: Champ 03")).toContain("Jungle");
    expect(laneText("Blue pick 1: Champ 01")).toContain("auto");
  });

  it("puts a champion in its typical lane, whatever the pick order", async () => {
    const user = setup();
    await user.click(tile(5)); // a bottom laner, picked first

    expect(laneText("Blue pick 1: Champ 05")).toContain("Bottom");
  });

  it("a manual choice locks the lane and Auto releases it", async () => {
    const user = setup();
    await user.click(tile(1));
    const select = screen.getByLabelText("Blue pick 1 lane") as HTMLSelectElement;

    await user.selectOptions(select, "support");
    expect(laneText("Blue pick 1: Champ 01")).toContain("Support");
    expect(laneText("Blue pick 1: Champ 01")).not.toContain("auto");

    await user.selectOptions(select, "");
    expect(laneText("Blue pick 1: Champ 01")).toContain("Top");
    expect(laneText("Blue pick 1: Champ 01")).toContain("auto");
  });

  it("disables only lanes another pick has locked by hand", async () => {
    const user = setup();
    await user.click(tile(1)); // blue 1
    await user.click(tile(2)); // red 1
    await user.click(tile(3)); // red 2
    await user.click(tile(4)); // blue 2

    // Blue 1 is merely auto = Top, so Top is still free for Blue 2 to choose.
    expect(laneOption("Blue pick 2 lane", "Top").disabled).toBe(false);

    await user.selectOptions(screen.getByLabelText("Blue pick 1 lane"), "top");
    expect(laneOption("Blue pick 2 lane", "Top").disabled).toBe(true);
    expect(laneOption("Blue pick 2 lane", "Jungle").disabled).toBe(false);
    // The other team is unaffected.
    expect(laneOption("Red pick 1 lane", "Top").disabled).toBe(false);
  });

  it("choosing a lane an auto pick has moves the auto pick away", async () => {
    const user = setup();
    await user.click(tile(1)); // blue 1: auto Top
    await user.click(tile(2));
    await user.click(tile(3));
    await user.click(tile(4)); // blue 2: auto Jungle

    await user.selectOptions(screen.getByLabelText("Blue pick 2 lane"), "top");
    expect(laneText("Blue pick 2: Champ 04")).toContain("Top");
    expect(laneText("Blue pick 1: Champ 01")).not.toContain("Top");
  });

  it("asks for the win chance after 10 picks with no lane clicks", async () => {
    const user = setup();
    for (let n = 1; n <= 10; n++) await user.click(tile(n));

    await waitFor(() => {
      const call = fetchMock.mock.calls.find((c) => c[0] === "/api/predict");
      expect(call).toBeDefined();
      const body = JSON.parse((call as [string, RequestInit])[1].body as string);
      expect(Object.keys(body.blue).sort()).toEqual(["bottom", "jungle", "middle", "support", "top"]);
      expect(Object.keys(body.red)).toHaveLength(5);
    });
  });
});

describe("fast-draft helpers", () => {
  it("picks a whole draft from the keyboard: type, Enter, repeat", async () => {
    const user = setup();
    for (const name of ["Champ 01", "Champ 02", "Champ 03"]) {
      await user.keyboard(`${name}{Enter}`);
    }

    expect(screen.getByLabelText("Blue pick 1: Champ 01")).toBeDefined();
    expect(screen.getByLabelText("Red pick 1: Champ 02")).toBeDefined();
    expect(screen.getByLabelText("Red pick 2: Champ 03")).toBeDefined();
  });

  it("Ctrl+Z undoes the last pick from anywhere", async () => {
    const user = setup();
    await user.click(tile(1));
    await user.click(tile(2));

    await user.keyboard("{Control>}z{/Control}");

    expect(screen.getByLabelText("Red pick 1: empty")).toBeDefined();
    expect(screen.getByLabelText("Blue pick 1: Champ 01")).toBeDefined();
  });

  it("Ctrl+Z leaves the draft alone while there is text in the search box", async () => {
    const user = setup();
    await user.click(tile(1));
    await user.type(screen.getByRole("searchbox", { name: "Search champions" }), "ch");

    await user.keyboard("{Control>}z{/Control}");

    expect(screen.getByLabelText("Blue pick 1: Champ 01")).toBeDefined();
  });

  it("asks which team you are on and defaults to Spectating", async () => {
    const user = setup();
    const group = screen.getByRole("radiogroup", { name: "Your team" });
    expect(within(group).getByRole("radio", { name: "Spectating" }).getAttribute("aria-checked")).toBe("true");

    await user.click(within(group).getByRole("radio", { name: "Red" }));
    expect(within(group).getByRole("radio", { name: "Red" }).getAttribute("aria-checked")).toBe("true");
  });
});

describe("lane matchup callouts", () => {
  const lanePayload = {
    lanes: [
      {
        role: "top",
        blue_id: 1,
        red_id: 2,
        games: 300,
        blue_win_rate: 0.62,
        edge: 12,
        level: "major",
        favors: "blue",
        low_data: false,
      },
    ],
  };

  it("shows a loud Strong/Weak verdict and chips on both pick cards", async () => {
    fetchMock.mockImplementation((url: string) =>
      url === "/api/lane-matchups"
        ? Promise.resolve(Response.json(lanePayload))
        : new Promise(() => {}),
    );
    const user = setup();
    await user.click(tile(1)); // blue pick 1: auto Top
    await user.click(tile(2)); // red pick 1: auto Top

    await waitFor(() => expect(screen.getByLabelText(/^Top matchup: Blue ahead/)).toBeDefined());
    expect(screen.getByLabelText(/^Top matchup: Blue ahead \+12\.0/)).toBeDefined();

    // Playing blue turns the same lane into Strong; playing red makes it Weak.
    const group = screen.getByRole("radiogroup", { name: "Your team" });
    await user.click(within(group).getByRole("radio", { name: "Blue" }));
    expect(screen.getByLabelText(/^Top matchup: Strong \+12\.0/)).toBeDefined();
    await user.click(within(group).getByRole("radio", { name: "Red" }));
    expect(screen.getByLabelText(/^Top matchup: Weak -12\.0/)).toBeDefined();

    // Each pick card carries its own chip: winning for blue, losing for red.
    expect(screen.getByLabelText("Blue pick 1: Champ 01").textContent).toContain("▲ +12.0");
    expect(screen.getByLabelText("Red pick 1: Champ 02").textContent).toContain("▼ -12.0");
  });

  it("asks the engine only once a lane has both champions", async () => {
    const user = setup();
    await user.click(tile(1));
    expect(fetchMock.mock.calls.some((c) => c[0] === "/api/lane-matchups")).toBe(false);
  });
});
