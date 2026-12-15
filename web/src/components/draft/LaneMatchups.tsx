"use client";

import Image from "next/image";
import { useEffect, useMemo, useState } from "react";

import type { Champion } from "@/lib/engine";
import { ROLES, picksOf } from "@/lib/draft";
import type { DraftState, Role, Side } from "@/lib/draft";
import { buildLaneRequest, describeLane } from "@/lib/lanes";
import type { LaneCallout, LaneMatchup, LaneMatchupResponse, Tone } from "@/lib/lanes";

const DEBOUNCE_MS = 150;

const LANE_SHORT: Record<Role, string> = {
  top: "Top",
  jungle: "Jungle",
  middle: "Mid",
  bottom: "Bot",
  support: "Support",
};

/**
 * Fetches how each lane is going whenever the draft changes. Quiet on purpose: if the
 * engine is slow or has no data, the strip just shows no verdicts and the rest of the
 * board keeps working. Old results stay on screen while new ones load, so nothing flickers.
 */
export function useLaneMatchups(state: DraftState): Map<Role, LaneMatchup> {
  const body = useMemo(() => {
    const request = buildLaneRequest(state);
    return request ? JSON.stringify(request) : null;
  }, [state]);
  const [lanes, setLanes] = useState<LaneMatchup[]>([]);

  useEffect(() => {
    if (body === null) return;
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      try {
        const response = await fetch("/api/lane-matchups", {
          method: "POST",
          headers: { "content-type": "application/json" },
          body,
          signal: controller.signal,
        });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const json = (await response.json()) as LaneMatchupResponse;
        setLanes(Array.isArray(json.lanes) ? json.lanes : []);
      } catch {
        if (!controller.signal.aborted) setLanes([]);
      }
    }, DEBOUNCE_MS);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [body]);

  // With nothing to compare (no lane has both champions yet) there is nothing to show,
  // whatever an earlier draft left behind.
  return useMemo(
    () => new Map((body === null ? [] : lanes).map((lane) => [lane.role, lane])),
    [body, lanes],
  );
}

const TONE_CELL: Record<Tone, string> = {
  good: "bg-emerald-500/15 ring-emerald-400/50",
  bad: "bg-red-500/15 ring-red-400/50",
  blue: "bg-sky-500/15 ring-sky-400/50",
  red: "bg-rose-500/15 ring-rose-400/50",
  even: "bg-white/[0.03] ring-white/10",
  none: "bg-white/[0.02] ring-white/5",
};

const TONE_TEXT: Record<Tone, string> = {
  good: "text-emerald-300",
  bad: "text-red-300",
  blue: "text-sky-300",
  red: "text-rose-300",
  even: "text-slate-400",
  none: "text-slate-500",
};

// A major advantage is loud on purpose: a stronger ring, a glow and a bolder label.
const TONE_GLOW: Record<Tone, string> = {
  good: "shadow-[0_0_14px_rgba(52,211,153,0.45)] ring-2",
  bad: "shadow-[0_0_14px_rgba(248,113,113,0.45)] ring-2",
  blue: "shadow-[0_0_14px_rgba(56,189,248,0.45)] ring-2",
  red: "shadow-[0_0_14px_rgba(251,113,133,0.45)] ring-2",
  even: "ring-1",
  none: "ring-1",
};

/**
 * One cell per lane: both laners and who is ahead. `viewer` makes the lane Strong or Weak
 * for you ("I am blue"); without it the lane names the team that is ahead.
 */
export function LaneMatchupStrip({
  state,
  champions,
  lanes,
  viewer,
}: {
  state: DraftState;
  champions: ReadonlyMap<number, Champion>;
  lanes: ReadonlyMap<Role, LaneMatchup>;
  viewer: Side | null;
}) {
  const blue = picksOf(state, "blue");
  const red = picksOf(state, "red");
  const laner = (picks: typeof blue, role: Role) => {
    const pick = picks.find((p) => p.role === role && p.championId !== null);
    return pick ? champions.get(pick.championId as number) : undefined;
  };

  return (
    <section aria-label="Lane matchups" className="grid h-[68px] shrink-0 grid-cols-5 gap-1.5">
      {ROLES.map((role) => {
        const lane = lanes.get(role);
        const b = laner(blue, role);
        const r = laner(red, role);
        const callout: LaneCallout | null = lane
          ? describeLane(lane, viewer)
          : null;
        const tone: Tone = callout?.tone ?? "none";
        const major = callout?.strength === "major";
        return (
          <div
            key={role}
            aria-label={`${LANE_SHORT[role]} matchup: ${
              callout
                ? `${callout.label}${callout.points ? ` ${callout.points}` : ""}`
                : b && r
                  ? "loading"
                  : "waiting for both picks"
            }`}
            title={lane ? laneTitle(lane, b, r) : undefined}
            className={`flex min-w-0 flex-col justify-between rounded-md px-1.5 py-1 transition-shadow ${TONE_CELL[tone]} ${
              major ? TONE_GLOW[tone] : "ring-1"
            }`}
          >
            <p className="flex items-center justify-between text-[10px] uppercase tracking-wide text-slate-500">
              <span>{LANE_SHORT[role]}</span>
              {lane?.low_data && callout?.strength && (
                <span className="text-amber-300" title="Few games behind this number">
                  few games
                </span>
              )}
            </p>
            <div className="flex items-center justify-between gap-1">
              <Laner champion={b} side="blue" />
              <p className={`min-w-0 text-center leading-tight ${TONE_TEXT[tone]}`}>
                {callout ? (
                  <>
                    <span
                      className={`block truncate ${major ? "text-xs font-bold uppercase" : "text-[11px] font-semibold"}`}
                    >
                      {major && callout.tone !== "even" ? "▲ " : ""}
                      {callout.label}
                    </span>
                    {callout.points && (
                      <span className={`block ${major ? "text-sm font-bold" : "text-xs"}`}>
                        {callout.points}
                      </span>
                    )}
                  </>
                ) : (
                  <span className="text-[11px] text-slate-600">{b && r ? "…" : "vs"}</span>
                )}
              </p>
              <Laner champion={r} side="red" />
            </div>
          </div>
        );
      })}
    </section>
  );
}

function Laner({ champion, side }: { champion: Champion | undefined; side: Side }) {
  return (
    <span
      className={`flex h-7 w-7 shrink-0 items-center justify-center overflow-hidden rounded bg-black/30 ring-1 ${
        side === "blue" ? "ring-sky-400/40" : "ring-rose-400/40"
      }`}
    >
      {champion && (
        <Image src={champion.image_url} alt={champion.name} width={28} height={28} className="h-7 w-7" />
      )}
    </span>
  );
}

function laneTitle(lane: LaneMatchup, b: Champion | undefined, r: Champion | undefined): string {
  if (lane.games === 0) return `No recorded games of ${b?.name ?? "?"} against ${r?.name ?? "?"} in this lane.`;
  const wins = Math.round(lane.blue_win_rate * 100);
  return `${b?.name ?? "Blue"} vs ${r?.name ?? "Red"}: ${lane.games} games in this lane across all stored patches. Smoothed blue win rate ${wins}%.`;
}
