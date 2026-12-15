"use client";

import Image from "next/image";
import { useEffect, useMemo, useRef, useState } from "react";

import type { Champion } from "@/lib/engine";
import { ROLES, SIDES, currentStep } from "@/lib/draft";
import type { DraftState, Role, Side } from "@/lib/draft";
import {
  buildRecommendRequest,
  canRecommend,
  defaultTarget,
  formatScore,
  formatWinRate,
} from "@/lib/recommend";
import type { Candidate, RecommendResponse } from "@/lib/recommend";

const DEBOUNCE_MS = 300;
const CARD_COUNT = 5;
const POPOVER_ID = "recommendation-popover";

const SIDE_LABEL: Record<Side, string> = { blue: "Blue", red: "Red" };
const ROLE_LABEL: Record<Role, string> = {
  top: "Top",
  jungle: "Jungle",
  middle: "Mid",
  bottom: "Bottom",
  support: "Support",
};
// Short labels keep the header on one line; the full name stays as the accessible name.
const ROLE_SHORT: Record<Role, string> = {
  top: "Top",
  jungle: "Jng",
  middle: "Mid",
  bottom: "Bot",
  support: "Sup",
};
const SIDE_ACTIVE: Record<Side, string> = {
  blue: "bg-sky-500/20 text-sky-200 ring-1 ring-sky-400/50",
  red: "bg-rose-500/20 text-rose-200 ring-1 ring-rose-400/50",
};

type Load =
  | { status: "idle" }
  | { status: "loading"; previous: RecommendResponse | null }
  | { status: "ok"; data: RecommendResponse }
  | { status: "error"; message: string };

/** What the popover under the strip is showing. Only one is open at a time. */
type Popover = { kind: "info"; championId: number } | { kind: "avoid" } | { kind: "notes" } | null;

/**
 * A compact, fixed-height strip with the engine's recommendations for the current draft.
 * It never grows: anything longer than a card (explanations, the avoid list, warnings)
 * opens in a popover that floats over the layout. This component only displays: every
 * score, win rate and explanation is computed by the engine.
 */
export function RecommendationPanel({
  champions,
  state,
  onPick,
  mySide = null,
}: {
  champions: Champion[];
  state: DraftState;
  /** The team the user plays on; recommendations then stay on that team between turns. */
  mySide?: Side | null;
  /** Called when a recommended champion is clicked while it is that side's pick. */
  onPick: (championId: number) => void;
}) {
  const byId = useMemo(() => new Map(champions.map((c) => [c.id, c])), [champions]);
  const auto = defaultTarget(state, mySide);
  const [sideOverride, setSideOverride] = useState<Side | null>(null);
  const [roleOverride, setRoleOverride] = useState<Role | null>(null);
  const [highlighted, setHighlighted] = useState<number | null>(null);
  const [load, setLoad] = useState<Load>({ status: "idle" });
  const [popover, setPopover] = useState<Popover>(null);
  // Hovering or focusing a card previews its explanation without a click.
  const [hovered, setHovered] = useState<number | null>(null);
  const rootRef = useRef<HTMLElement>(null);

  const side = sideOverride ?? auto.side;
  const role = roleOverride ?? auto.role;
  const enabled = canRecommend(state);
  // The request body as a string: a stable value for the effect to depend on.
  const body = useMemo(
    () => (enabled ? JSON.stringify(buildRecommendRequest(state, side, role)) : null),
    [enabled, state, side, role],
  );

  useEffect(() => {
    if (body === null) return;
    const controller = new AbortController();

    const timer = setTimeout(async () => {
      setLoad((prev) => ({
        status: "loading",
        previous: prev.status === "ok" ? prev.data : prev.status === "loading" ? prev.previous : null,
      }));
      try {
        const response = await fetch("/api/recommend", {
          method: "POST",
          headers: { "content-type": "application/json" },
          body,
          signal: controller.signal,
        });
        const json = await response.json().catch(() => null);
        if (!response.ok) {
          const reason = json && typeof json.error === "string" ? json.error : `HTTP ${response.status}`;
          throw new Error(reason);
        }
        setLoad({ status: "ok", data: json as RecommendResponse });
      } catch (error) {
        if (controller.signal.aborted) return; // a newer request replaced this one
        setLoad({
          status: "error",
          message: error instanceof Error ? error.message : "Unknown error",
        });
      }
    }, DEBOUNCE_MS);

    // On every draft change: drop the pending timer and cancel the in-flight request.
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [body]);

  // Close the popover on Escape or on a click outside the strip.
  useEffect(() => {
    if (popover === null) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setPopover(null);
    };
    const onPointerDown = (event: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) setPopover(null);
    };
    document.addEventListener("keydown", onKeyDown);
    document.addEventListener("mousedown", onPointerDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      document.removeEventListener("mousedown", onPointerDown);
    };
  }, [popover]);

  const step = currentStep(state);
  const canPickNow = step?.side === side;
  const handleClick = (candidate: Candidate) => {
    setHighlighted(candidate.champion_id);
    if (canPickNow) onPick(candidate.champion_id);
  };
  const toggle = (next: Exclude<Popover, null>) =>
    setPopover((current) => {
      const same =
        current !== null &&
        current.kind === next.kind &&
        (current.kind !== "info" || (next.kind === "info" && current.championId === next.championId));
      return same ? null : next;
    });

  const data =
    load.status === "ok" ? load.data : load.status === "loading" ? load.previous : null;
  const loading = load.status === "loading";
  const shown: Popover =
    popover ?? (hovered !== null ? { kind: "info", championId: hovered } : null);

  const allCandidates = data ? [...data.candidates, ...data.avoid] : [];
  const infoCandidate =
    shown?.kind === "info"
      ? allCandidates.find((c) => c.champion_id === shown.championId)
      : undefined;
  const notes = enabled && data ? data.warnings : [];

  return (
    <section
      ref={rootRef}
      aria-label="Recommendations"
      className="relative h-[116px] min-h-0 shrink-0 rounded-md border border-white/10 bg-white/[0.03] p-2"
    >
      <div className="flex h-6 items-center gap-2 text-xs">
        <h2 className="shrink-0 font-semibold uppercase tracking-wide text-slate-300">
          Recommended
        </h2>
        <Pills
          label="Recommend for side"
          value={side}
          onChange={(v) => setSideOverride(v as Side)}
          options={SIDES.map((s) => ({ value: s, label: SIDE_LABEL[s], full: SIDE_LABEL[s] }))}
          activeClass={(v) => SIDE_ACTIVE[v as Side]}
        />
        <Pills
          label="Recommend for lane"
          value={role}
          onChange={(v) => setRoleOverride(v as Role)}
          options={ROLES.map((r) => ({ value: r, label: ROLE_SHORT[r], full: ROLE_LABEL[r] }))}
          activeClass={() => "bg-white/15 text-white ring-1 ring-white/20"}
        />
        {(sideOverride !== null || roleOverride !== null) && (
          <button
            type="button"
            onClick={() => {
              setSideOverride(null);
              setRoleOverride(null);
            }}
            className="shrink-0 rounded px-1.5 py-0.5 text-slate-300 ring-1 ring-white/10 hover:bg-white/5 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400"
          >
            Auto
          </button>
        )}

        {/* Takes the spare room and truncates: warnings never push the header taller. */}
        <div className="flex min-w-0 flex-1 items-center justify-end">
          {notes.length > 0 && (
            <button
              type="button"
              aria-expanded={popover?.kind === "notes"}
              aria-controls={POPOVER_ID}
              title={notes.join("\n")}
              onClick={() => toggle({ kind: "notes" })}
              className="flex min-w-0 items-center gap-1 rounded px-1 text-amber-200 hover:bg-amber-300/10 focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-300"
            >
              <span aria-hidden className="shrink-0">
                ⚠
              </span>
              <span className="truncate">{notes[0]}</span>
              {notes.length > 1 && <span className="shrink-0">+{notes.length - 1}</span>}
            </button>
          )}
        </div>

        <span
          aria-hidden
          title={loading ? "Updating…" : undefined}
          className={`h-1.5 w-1.5 shrink-0 rounded-full ${
            loading ? "animate-pulse bg-amber-300 motion-reduce:animate-none" : "bg-transparent"
          }`}
        />
        {data?.patch && <span className="hidden shrink-0 text-slate-500 lg:inline">Patch {data.patch}</span>}
        {data && data.avoid.length > 0 && (
          <button
            type="button"
            aria-expanded={popover?.kind === "avoid"}
            aria-controls={POPOVER_ID}
            onClick={() => toggle({ kind: "avoid" })}
            className="shrink-0 rounded px-1.5 py-0.5 text-slate-300 ring-1 ring-white/10 hover:bg-white/5 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400"
          >
            Why not these?
          </button>
        )}
      </div>

      <div aria-live="polite" className="mt-1.5 h-[68px]">
        {!enabled ? (
          <Message>Draft complete: no more recommendations.</Message>
        ) : load.status === "error" ? (
          <Message tone="warn" title={load.message}>
            Recommendations unavailable: {load.message}
          </Message>
        ) : loading && data === null ? (
          <>
            <p className="sr-only">Loading recommendations…</p>
            <CardGrid>
              {Array.from({ length: CARD_COUNT }, (_, i) => (
                <li
                  key={i}
                  aria-hidden
                  className="h-[68px] animate-pulse rounded-md bg-white/5 motion-reduce:animate-none"
                />
              ))}
            </CardGrid>
          </>
        ) : data === null ? (
          <Message>Recommendations will appear here.</Message>
        ) : data.candidates.length === 0 ? (
          <Message>No recommendations for this lane yet.</Message>
        ) : (
          <CardGrid label="Recommended champions" dim={loading}>
            {data.candidates.slice(0, CARD_COUNT).map((candidate) => (
              <CandidateCard
                key={candidate.champion_id}
                candidate={candidate}
                champion={byId.get(candidate.champion_id)}
                highlighted={highlighted === candidate.champion_id}
                clickable={canPickNow}
                infoOpen={popover?.kind === "info" && popover.championId === candidate.champion_id}
                onClick={() => handleClick(candidate)}
                onInfo={() => toggle({ kind: "info", championId: candidate.champion_id })}
                onHover={(on) => setHovered(on ? candidate.champion_id : null)}
              />
            ))}
          </CardGrid>
        )}
      </div>

      {shown !== null && data && (
        <div
          id={POPOVER_ID}
          role="region"
          aria-label={
            shown.kind === "avoid" ? "Why not these" : shown.kind === "notes" ? "Notes" : "Why this pick"
          }
          className="absolute inset-x-0 top-full z-20 mt-1 max-h-72 overflow-y-auto rounded-md border border-white/15 bg-slate-900 p-3 text-sm shadow-xl shadow-black/50"
        >
          {shown.kind === "notes" && (
            <ul className="flex flex-col gap-1 text-xs text-amber-200">
              {data.warnings.map((warning) => (
                <li key={warning}>{warning}</li>
              ))}
            </ul>
          )}
          {shown.kind === "info" && infoCandidate && (
            <Explanation
              candidate={infoCandidate}
              champion={byId.get(infoCandidate.champion_id)}
              onHighlight={() => setHighlighted(infoCandidate.champion_id)}
            />
          )}
          {shown.kind === "avoid" && (
            <ol aria-label="Champions to avoid" className="flex flex-col gap-3">
              {data.avoid.map((candidate) => (
                <li key={candidate.champion_id}>
                  <Explanation
                    candidate={candidate}
                    champion={byId.get(candidate.champion_id)}
                    onHighlight={() => setHighlighted(candidate.champion_id)}
                  />
                </li>
              ))}
            </ol>
          )}
        </div>
      )}
    </section>
  );
}

function Message({
  children,
  tone,
  title,
}: {
  children: React.ReactNode;
  tone?: "warn";
  title?: string;
}) {
  return (
    <p
      title={title}
      className={`flex h-full items-center justify-center truncate px-2 text-center text-xs ${
        tone === "warn" ? "text-amber-300" : "text-slate-400"
      }`}
    >
      {children}
    </p>
  );
}

/** Five equal columns; below ~150px per card it scrolls sideways instead of squeezing. */
function CardGrid({
  children,
  label,
  dim,
}: {
  children: React.ReactNode;
  label?: string;
  dim?: boolean;
}) {
  return (
    <ol
      aria-label={label}
      className={`grid h-[68px] auto-cols-[minmax(150px,1fr)] grid-flow-col gap-2 overflow-x-auto transition-opacity ${
        dim ? "opacity-60" : ""
      }`}
    >
      {children}
    </ol>
  );
}

function Pills({
  label,
  value,
  onChange,
  options,
  activeClass,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  options: { value: string; label: string; full: string }[];
  activeClass: (value: string) => string;
}) {
  return (
    <div
      role="radiogroup"
      aria-label={label}
      className="flex shrink-0 items-center gap-0.5 rounded-md bg-black/30 p-0.5"
    >
      {options.map((option) => {
        const checked = option.value === value;
        return (
          <button
            key={option.value}
            type="button"
            role="radio"
            aria-checked={checked}
            aria-label={option.full}
            onClick={() => onChange(option.value)}
            className={`rounded px-1.5 py-0.5 leading-none transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400 ${
              checked ? activeClass(option.value) : "text-slate-400 hover:bg-white/5 hover:text-slate-200"
            }`}
          >
            {option.label}
          </button>
        );
      })}
    </div>
  );
}

function scoreColor(score: number): string {
  return score >= 0 ? "text-emerald-300" : "text-rose-300";
}

function CandidateCard({
  candidate,
  champion,
  highlighted,
  clickable,
  infoOpen,
  onClick,
  onInfo,
  onHover,
}: {
  candidate: Candidate;
  champion: Champion | undefined;
  highlighted: boolean;
  clickable: boolean;
  infoOpen: boolean;
  onClick: () => void;
  onInfo: () => void;
  onHover: (on: boolean) => void;
}) {
  const name = champion?.name ?? `Champion #${candidate.champion_id}`;
  const lowData = candidate.factors.some((factor) => factor.low_data);
  return (
    <li
      className="relative min-w-0"
      onMouseEnter={() => onHover(true)}
      onMouseLeave={() => onHover(false)}
    >
      <button
        type="button"
        onClick={onClick}
        onFocus={() => onHover(true)}
        onBlur={() => onHover(false)}
        aria-label={`${name}, ${formatScore(candidate.score)} points`}
        title={clickable ? `Pick ${name}` : undefined}
        className={`flex h-[68px] w-full items-center gap-2 rounded-md bg-black/20 p-2 pr-7 text-left focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400 ${
          highlighted ? "ring-2 ring-amber-300" : "ring-1 ring-white/10"
        } ${clickable ? "cursor-pointer hover:bg-white/5" : "cursor-default"}`}
      >
        <span className="flex h-8 w-8 shrink-0 items-center justify-center overflow-hidden rounded bg-black/30 ring-1 ring-white/10">
          {champion && <Image src={champion.image_url} alt="" width={32} height={32} />}
        </span>
        <span className="min-w-0 flex-1">
          <span className="flex items-baseline gap-1.5">
            <span className="truncate text-xs font-semibold text-slate-100">{name}</span>
            <span className={`shrink-0 text-xs font-semibold ${scoreColor(candidate.score)}`}>
              {formatScore(candidate.score)}
            </span>
          </span>
          <span
            title={`${candidate.games} games`}
            className="mt-0.5 block truncate text-[11px] text-slate-400"
          >
            {formatWinRate(candidate.win_rate)} · {candidate.games}g
          </span>
          {lowData && (
            <span className="mt-0.5 inline-block rounded bg-amber-300/15 px-1 text-[10px] leading-4 text-amber-200">
              low data
            </span>
          )}
        </span>
      </button>
      <button
        type="button"
        aria-label={`Why ${name}?`}
        aria-expanded={infoOpen}
        aria-controls={POPOVER_ID}
        onClick={onInfo}
        className="absolute right-1 top-1 flex h-5 w-5 items-center justify-center rounded-full text-[11px] text-slate-400 ring-1 ring-white/10 hover:bg-white/10 hover:text-slate-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400"
      >
        i
      </button>
    </li>
  );
}

/** The long form of one candidate: the engine's sentence plus every factor behind it. */
function Explanation({
  candidate,
  champion,
  onHighlight,
}: {
  candidate: Candidate;
  champion: Champion | undefined;
  onHighlight: () => void;
}) {
  const name = champion?.name ?? `Champion #${candidate.champion_id}`;
  return (
    <div onMouseEnter={onHighlight}>
      <div className="flex flex-wrap items-baseline gap-x-3">
        <span className="text-sm font-semibold text-slate-100">{name}</span>
        <span className={`text-sm font-semibold ${scoreColor(candidate.score)}`}>
          {formatScore(candidate.score)}
        </span>
        <span className="text-xs text-slate-400">
          {formatWinRate(candidate.win_rate)} · {candidate.games} games
        </span>
      </div>
      <p className="mt-0.5 text-xs text-slate-300">{candidate.summary}</p>
      {candidate.factors.length > 0 && (
        <ul className="mt-1.5 flex flex-wrap gap-1">
          {candidate.factors.map((factor, index) => (
            <li
              key={`${factor.kind}-${factor.label}-${index}`}
              title={factor.detail}
              className="rounded bg-white/5 px-1.5 py-0.5 text-[11px] text-slate-300"
            >
              {factor.label}
              {factor.low_data && (
                <span className="ml-1 rounded bg-amber-300/15 px-1 text-amber-200">low data</span>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
