/**
 * Pure champion-list helpers: no React, no fetching. Easy to unit-test, and the
 * grid component stays a thin display layer on top of them.
 */

import type { Champion } from "@/lib/engine";

export const ALL_TAGS = "All";

export type ChampionFilter = {
  query: string;
  /** A class tag such as "Mage", or ALL_TAGS for no tag filter. */
  tag: string;
};

/**
 * Lowercase and drop everything except letters and digits, so punctuation and spaces
 * don't matter: "Kog'Maw", "kog maw" and "kogmaw" all become "kogmaw".
 */
export function normalizeName(value: string): string {
  return value.toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
}

/** Unique class tags present in the data, sorted. Derived, never hardcoded. */
export function classTags(champions: readonly Champion[]): string[] {
  return [...new Set(champions.flatMap((c) => c.tags))].sort();
}

/**
 * Champions matching the search text (by display name OR Data Dragon slug, so
 * "monkeyking" finds Wukong) and the selected class tag. Keeps the input order.
 */
export function filterChampions(
  champions: readonly Champion[],
  { query, tag }: ChampionFilter,
): Champion[] {
  const needle = normalizeName(query);
  return champions.filter((champion) => {
    if (tag !== ALL_TAGS && !champion.tags.includes(tag)) return false;
    if (!needle) return true;
    return (
      normalizeName(champion.name).includes(needle) ||
      normalizeName(champion.slug).includes(needle)
    );
  });
}
