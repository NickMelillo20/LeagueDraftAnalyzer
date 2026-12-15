"use client";

import { useEffect, useMemo, useRef, useState } from "react";

import { ChampionTile } from "@/components/champions/ChampionTile";
import { ALL_TAGS, classTags, filterChampions } from "@/lib/champions";
import type { Champion } from "@/lib/engine";

/**
 * Searchable, filterable champion picker.
 *
 * A Client Component because it holds interactive state (the search box and the
 * selected tag). The data arrives as props from a Server Component, and all the
 * filtering rules live in lib/champions.ts, so this file only wires state to UI.
 *
 * Built for speed during a draft: the search box has focus from the start, typing narrows
 * the list, Enter picks the first champion that is still available, Escape clears the
 * search, and after every pick the box is cleared and focused again, so a whole draft can
 * be entered from the keyboard without touching the mouse.
 *
 * Layout: it fills whatever height its parent gives it. The toolbar stays put and only
 * the grid underneath scrolls, so the page itself never needs to.
 */
export function ChampionGrid({
  champions,
  onSelect,
  disabledIds,
}: {
  champions: Champion[];
  /** Optional: makes tiles clickable (used by the draft board). */
  onSelect?: (champion: Champion) => void;
  /** Optional: champion ids that cannot be selected. */
  disabledIds?: ReadonlySet<number>;
}) {
  const [query, setQuery] = useState("");
  const [tag, setTag] = useState(ALL_TAGS);
  const searchRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (onSelect) searchRef.current?.focus();
  }, [onSelect]);

  const tags = useMemo(() => [ALL_TAGS, ...classTags(champions)], [champions]);
  const visible = useMemo(
    () => filterChampions(champions, { query, tag }),
    [champions, query, tag],
  );

  const choose = (champion: Champion) => {
    onSelect?.(champion);
    setQuery("");
    searchRef.current?.focus();
  };

  const onSearchKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Escape") {
      setQuery("");
    } else if (event.key === "Enter" && onSelect) {
      const first = visible.find((champion) => !disabledIds?.has(champion.id));
      if (first) choose(first);
    }
  };

  return (
    <section className="flex h-full min-h-0 flex-col gap-2">
      <div className="flex shrink-0 items-center gap-2">
        <input
          type="search"
          aria-label="Search champions"
          placeholder={onSelect ? "Type a name, Enter to pick" : "Search champions…"}
          ref={searchRef}
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          onKeyDown={onSearchKeyDown}
          className="w-52 shrink-0 rounded-md border border-white/10 bg-white/5 px-2.5 py-1.5 text-sm placeholder:text-slate-500 focus:border-sky-400/60 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400"
        />
        <div
          role="group"
          aria-label="Filter by class"
          className="flex min-w-0 flex-1 gap-1 overflow-x-auto py-0.5 [scrollbar-width:none]"
        >
          {tags.map((t) => (
            <button
              key={t}
              type="button"
              aria-pressed={tag === t}
              onClick={() => setTag(t)}
              className={`shrink-0 rounded-full px-2.5 py-0.5 text-xs ring-1 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400 ${
                tag === t
                  ? "bg-sky-500/20 text-sky-200 ring-sky-400/50"
                  : "text-slate-400 ring-white/10 hover:bg-white/5 hover:text-slate-200"
              }`}
            >
              {t}
            </button>
          ))}
        </div>
        <p className="shrink-0 text-xs text-slate-500" aria-live="polite">
          {visible.length} {visible.length === 1 ? "champion" : "champions"}
        </p>
      </div>

      {visible.length === 0 ? (
        <p className="py-8 text-center text-sm text-slate-400">
          No champions match that search.
        </p>
      ) : (
        <div className="relative min-h-0 flex-1 overflow-y-auto pr-1 [scrollbar-width:thin]">
          <ul className="grid grid-cols-[repeat(auto-fill,minmax(64px,1fr))] gap-0.5">
            {visible.map((champion) => (
              <ChampionTile
                key={champion.id}
                champion={champion}
                onSelect={onSelect ? choose : undefined}
                disabled={disabledIds?.has(champion.id)}
              />
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
