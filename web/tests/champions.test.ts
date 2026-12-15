import { describe, expect, it } from "vitest";

import { ALL_TAGS, classTags, filterChampions, normalizeName } from "@/lib/champions";

import { SAMPLE_CHAMPIONS } from "./fixtures/champions";

const names = (query: string, tag = ALL_TAGS) =>
  filterChampions(SAMPLE_CHAMPIONS, { query, tag }).map((c) => c.name);

describe("normalizeName", () => {
  it.each([
    ["Kog'Maw", "kogmaw"],
    ["kog maw", "kogmaw"],
    ["Nunu & Willump", "nunuwillump"],
    ["  AATROX ", "aatrox"],
  ])("%s -> %s", (input, expected) => {
    expect(normalizeName(input)).toBe(expected);
  });
});

describe("filterChampions", () => {
  it("returns everything for an empty query and All tag", () => {
    expect(names("")).toEqual(["Aatrox", "Kog'Maw", "Nunu & Willump", "Wukong"]);
  });

  it("ignores punctuation, spaces and case", () => {
    expect(names("kogmaw")).toEqual(["Kog'Maw"]);
    expect(names("KOG MAW")).toEqual(["Kog'Maw"]);
    expect(names("kog'")).toEqual(["Kog'Maw"]);
  });

  it("matches partial names", () => {
    expect(names("nunu")).toEqual(["Nunu & Willump"]);
    expect(names("willump")).toEqual(["Nunu & Willump"]);
  });

  it("matches the Data Dragon slug as well as the display name", () => {
    expect(names("monkeyking")).toEqual(["Wukong"]);
  });

  it("filters by class tag", () => {
    expect(names("", "Mage")).toEqual(["Kog'Maw", "Nunu & Willump"]);
    expect(names("", "Tank")).toEqual(["Nunu & Willump", "Wukong"]);
  });

  it("combines query and tag", () => {
    expect(names("w", "Tank")).toEqual(["Nunu & Willump", "Wukong"]);
    expect(names("aatrox", "Mage")).toEqual([]);
  });

  it("returns an empty list when nothing matches", () => {
    expect(names("zzz")).toEqual([]);
  });
});

describe("classTags", () => {
  it("derives unique sorted tags from the data", () => {
    expect(classTags(SAMPLE_CHAMPIONS)).toEqual(["Fighter", "Mage", "Marksman", "Tank"]);
  });

  it("is empty for no champions", () => {
    expect(classTags([])).toEqual([]);
  });
});
