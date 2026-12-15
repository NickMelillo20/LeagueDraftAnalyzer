// @vitest-environment jsdom
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ChampionGrid } from "@/components/champions/ChampionGrid";

import { SAMPLE_CHAMPIONS } from "./fixtures/champions";

// next/image needs Next's runtime config; a plain <img> is enough to test the grid.
vi.mock("next/image", () => ({
  default: ({ src, alt }: { src: string; alt: string }) => (
    // eslint-disable-next-line @next/next/no-img-element
    <img src={src} alt={alt} />
  ),
}));

afterEach(cleanup);

const visibleNames = () =>
  within(screen.getByRole("list"))
    .getAllByRole("listitem")
    .map((item) => item.querySelector("[data-champion-name]")?.textContent);

describe("ChampionGrid", () => {
  it("shows every champion initially", () => {
    render(<ChampionGrid champions={SAMPLE_CHAMPIONS} />);

    expect(visibleNames()).toEqual(["Aatrox", "Kog'Maw", "Nunu & Willump", "Wukong"]);
    expect(screen.getByText("4 champions")).toBeDefined();
  });

  it("filters as you type", async () => {
    const user = userEvent.setup();
    render(<ChampionGrid champions={SAMPLE_CHAMPIONS} />);

    await user.type(screen.getByRole("searchbox", { name: "Search champions" }), "kog");

    expect(visibleNames()).toEqual(["Kog'Maw"]);
    expect(screen.getByText("1 champion")).toBeDefined();
  });

  it("filters by class tag", async () => {
    const user = userEvent.setup();
    render(<ChampionGrid champions={SAMPLE_CHAMPIONS} />);

    const tank = screen.getByRole("button", { name: "Tank" });
    await user.click(tank);

    expect(tank.getAttribute("aria-pressed")).toBe("true");
    expect(visibleNames()).toEqual(["Nunu & Willump", "Wukong"]);
  });

  it("shows a message when nothing matches", async () => {
    const user = userEvent.setup();
    render(<ChampionGrid champions={SAMPLE_CHAMPIONS} />);

    await user.type(screen.getByRole("searchbox"), "zzz");

    expect(screen.queryByRole("list")).toBeNull();
    expect(screen.getByText("No champions match that search.")).toBeDefined();
  });
});

describe("ChampionGrid as a picker", () => {
  it("calls onSelect for an enabled tile and blocks disabled ones", async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    render(
      <ChampionGrid
        champions={SAMPLE_CHAMPIONS}
        onSelect={onSelect}
        disabledIds={new Set([266])}
      />,
    );

    const aatrox = screen.getByRole("button", { name: /^Aatrox/ });
    const wukong = screen.getByRole("button", { name: /^Wukong/ });
    expect((aatrox as HTMLButtonElement).disabled).toBe(true);

    await user.click(aatrox);
    expect(onSelect).not.toHaveBeenCalled();

    await user.click(wukong);
    expect(onSelect).toHaveBeenCalledWith(expect.objectContaining({ id: 62 }));
  });

  it("scrolls only the grid: the picker fills its parent and the list sits in a scroll box", () => {
    const { container } = render(<ChampionGrid champions={SAMPLE_CHAMPIONS} />);

    const root = container.firstElementChild as HTMLElement;
    expect(root.className).toContain("h-full");
    expect(root.className).toContain("min-h-0");
    const list = screen.getByRole("list");
    expect(list.parentElement?.className).toContain("overflow-y-auto");
  });
});

describe("ChampionGrid keyboard flow (when picking is on)", () => {
  const box = () => screen.getByRole("searchbox", { name: "Search champions" }) as HTMLInputElement;

  it("starts with the search box focused", () => {
    render(<ChampionGrid champions={SAMPLE_CHAMPIONS} onSelect={vi.fn()} />);
    expect(document.activeElement).toBe(box());
  });

  it("does not grab focus when it is only a list", () => {
    render(<ChampionGrid champions={SAMPLE_CHAMPIONS} />);
    expect(document.activeElement).not.toBe(box());
  });

  it("Enter picks the first match, then clears and refocuses the box", async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    render(<ChampionGrid champions={SAMPLE_CHAMPIONS} onSelect={onSelect} />);

    await user.type(box(), "wu{Enter}");

    expect(onSelect).toHaveBeenCalledTimes(1);
    expect(onSelect.mock.calls[0][0].name).toBe("Wukong");
    expect(box().value).toBe("");
    expect(document.activeElement).toBe(box());
  });

  it("Enter skips champions that are already taken", async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    render(
      <ChampionGrid champions={SAMPLE_CHAMPIONS} onSelect={onSelect} disabledIds={new Set([266])} />,
    );

    await user.type(box(), "{Enter}"); // empty search: the first AVAILABLE champion

    expect(onSelect.mock.calls[0][0].name).toBe("Kog'Maw");
  });

  it("Enter does nothing when nothing matches, and Escape clears the search", async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    render(<ChampionGrid champions={SAMPLE_CHAMPIONS} onSelect={onSelect} />);

    await user.type(box(), "zzz{Enter}");
    expect(onSelect).not.toHaveBeenCalled();

    await user.keyboard("{Escape}");
    expect(box().value).toBe("");
  });

  it("clicking a tile also clears the search and refocuses the box", async () => {
    const user = userEvent.setup();
    const onSelect = vi.fn();
    render(<ChampionGrid champions={SAMPLE_CHAMPIONS} onSelect={onSelect} />);

    await user.type(box(), "aat");
    await user.click(screen.getByRole("button", { name: /Aatrox/ }));

    expect(onSelect).toHaveBeenCalledTimes(1);
    expect(box().value).toBe("");
    expect(document.activeElement).toBe(box());
  });
});
