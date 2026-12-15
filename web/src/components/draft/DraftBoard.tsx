"use client";

import Image from "next/image";
import { useEffect, useMemo, useReducer, useState } from "react";

import { ChampionGrid } from "@/components/champions/ChampionGrid";
import { LaneMatchupStrip, useLaneMatchups } from "@/components/draft/LaneMatchups";
import { RecommendationPanel } from "@/components/draft/RecommendationPanel";
import { WinProbabilityBar } from "@/components/draft/WinProbabilityBar";
import type { Champion } from "@/lib/engine";
import {
  ROLES,
  currentStep,
  draftReducer,
  effectiveRoles,
  initialDraftState,
  isComplete,
  picksOf,
  unavailableIds,
} from "@/lib/draft";
import type { DraftState, Role, RoleWeights, Side, Step } from "@/lib/draft";
import { chipFor } from "@/lib/lanes";
import type { LaneMatchup } from "@/lib/lanes";

const ROLE_LABEL: Record<Role, string> = {
  top: "Top",
  jungle: "Jungle",
  middle: "Mid",
  bottom: "Bottom",
  support: "Support",
};

const SIDE_LABEL: Record<Side, string> = { blue: "Blue", red: "Red" };

const SIDE_STYLE: Record<Side, string> = {
  blue: "border-sky-400/30 bg-sky-500/5",
  red: "border-rose-400/30 bg-rose-500/5",
};

const SIDE_TITLE: Record<Side, string> = { blue: "text-sky-300", red: "text-rose-300" };

function stepLabel(step: Step): string {
  return `${SIDE_LABEL[step.side]} pick ${step.slot + 1}`;
}

/**
 * The draft board, laid out to fit one screen (no page scrolling) from laptop size up:
 *
 *   toolbar:  patch | "Now: Blue pick 3" | Undo / Reset
 *   body:     [ blue team ] [ win chance, recommendations, champion picker ] [ red team ]
 *
 * Only the champion list scrolls, inside its own box. Below the `lg` breakpoint the
 * three columns simply stack and the page scrolls as usual.
 *
 * Lanes are filled in automatically (lib/draft/autoRoles.ts): the champion's usual lane
 * from the match data, or the order picked when there is none. A lane chosen by hand is
 * a lock and wins over the automatic one. `state` holds only those locks; `viewState` is
 * the same draft with every lane filled in, and is what the recommender and the win
 * chance use.
 *
 * All draft rules (order, duplicates, lane locks, undo) live in lib/draft; this
 * component only turns clicks into actions and state into markup.
 */
export function DraftBoard({ champions, patch }: { champions: Champion[]; patch: string }) {
  const [state, dispatch] = useReducer(draftReducer, undefined, initialDraftState);

  const byId = useMemo(() => new Map(champions.map((c) => [c.id, c])), [champions]);
  // How often each champion was played per lane (from the engine; {} when no stats yet).
  const weights = useMemo(
    () => new Map<number, RoleWeights>(champions.map((c) => [c.id, c.role_games ?? {}])),
    [champions],
  );
  const viewState = useMemo<DraftState>(
    () => ({ ...state, roles: effectiveRoles(state, weights) }),
    [state, weights],
  );
  // Which team the user is playing on: lane verdicts become Strong/Weak for them, and
  // recommendations stay on their team between turns. null = neutral (team colours).
  const [mySide, setMySide] = useState<Side | null>(null);
  const lanes = useLaneMatchups(viewState);

  // Ctrl+Z undoes the last pick from anywhere, except while editing text in the search
  // box (there it undoes typing, as people expect).
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (!(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== "z") return;
      const target = event.target;
      if (target instanceof HTMLInputElement && target.value !== "") return;
      event.preventDefault();
      dispatch({ type: "undo" });
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);
  const step = currentStep(state);
  const complete = isComplete(state);
  // Once the draft is complete nothing is selectable any more.
  const disabledIds = useMemo(
    () => (complete ? new Set(champions.map((c) => c.id)) : unavailableIds(state)),
    [complete, champions, state],
  );

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-2 lg:h-full">
      <div className="flex shrink-0 flex-wrap items-center gap-x-4 gap-y-1 rounded-md border border-white/10 bg-white/[0.03] px-3 py-1.5">
        <p className="text-xs uppercase tracking-wide text-slate-500">Patch {patch}</p>
        <p
          role="status"
          aria-label="Draft step"
          aria-live="polite"
          className="flex items-center gap-2 text-sm font-semibold"
        >
          <span
            aria-hidden="true"
            className={`h-2 w-2 rounded-full ${complete ? "bg-emerald-400" : "bg-amber-300"}`}
          />
          {step ? (
            <span>
              <span className="font-normal text-slate-400">Now: </span>
              {stepLabel(step)}
            </span>
          ) : (
            "Draft complete"
          )}
        </p>
        <div
          role="radiogroup"
          aria-label="Your team"
          className="flex items-center gap-1 text-xs text-slate-400"
        >
          <span aria-hidden="true">I&apos;m</span>
          {([null, "blue", "red"] as const).map((option) => (
            <button
              key={option ?? "any"}
              type="button"
              role="radio"
              aria-checked={mySide === option}
              onClick={() => setMySide(option)}
              className={`rounded-full px-2 py-0.5 ring-1 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400 ${
                mySide === option
                  ? option === "red"
                    ? "bg-rose-500/20 text-rose-200 ring-rose-400/50"
                    : option === "blue"
                      ? "bg-sky-500/20 text-sky-200 ring-sky-400/50"
                      : "bg-white/10 text-slate-200 ring-white/30"
                  : "ring-white/10 hover:bg-white/5 hover:text-slate-200"
              }`}
            >
              {option === null ? "Spectating" : SIDE_LABEL[option]}
            </button>
          ))}
        </div>
        <div className="ml-auto flex gap-1.5">
          <ActionButton
            onClick={() => dispatch({ type: "undo" })}
            disabled={state.entries.length === 0}
          >
            Undo
          </ActionButton>
          <ActionButton
            onClick={() => dispatch({ type: "reset" })}
            disabled={state.entries.length === 0}
          >
            Reset
          </ActionButton>
        </div>
      </div>

      <div className="grid min-h-0 flex-1 gap-2 lg:grid-cols-[minmax(250px,1fr)_minmax(0,2.4fr)_minmax(250px,1fr)]">
        <TeamColumn
          side="blue"
          state={state}
          viewState={viewState}
          step={step}
          byId={byId}
          lanes={lanes}
          onAssignRole={(slot, role) => dispatch({ type: "assignRole", side: "blue", slot, role })}
        />

        <div className="flex min-h-0 flex-col gap-2">
          <WinProbabilityBar state={viewState} />
          <LaneMatchupStrip state={viewState} champions={byId} lanes={lanes} viewer={mySide} />
          <RecommendationPanel
            champions={champions}
            state={viewState}
            mySide={mySide}
            onPick={(championId) => dispatch({ type: "select", championId })}
          />
          <div className="flex min-h-[320px] flex-1 flex-col lg:min-h-0">
            <ChampionGrid
              champions={champions}
              disabledIds={disabledIds}
              onSelect={(champion) => dispatch({ type: "select", championId: champion.id })}
            />
          </div>
        </div>

        <TeamColumn
          side="red"
          state={state}
          viewState={viewState}
          step={step}
          byId={byId}
          lanes={lanes}
          onAssignRole={(slot, role) => dispatch({ type: "assignRole", side: "red", slot, role })}
        />
      </div>
    </div>
  );
}

function ActionButton({
  children,
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      type="button"
      {...props}
      className="rounded-md border border-white/10 px-2.5 py-1 text-xs text-slate-200 transition-colors hover:bg-white/5 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400 disabled:cursor-not-allowed disabled:opacity-40"
    >
      {children}
    </button>
  );
}

function TeamColumn({
  side,
  state,
  viewState,
  step,
  byId,
  lanes,
  onAssignRole,
}: {
  side: Side;
  /** Only the lanes locked by hand. */
  state: DraftState;
  /** The same draft with every lane filled in. */
  viewState: DraftState;
  step: Step | null;
  byId: Map<number, Champion>;
  /** Lane verdicts by lane, for the strong/weak chip on each pick. */
  lanes: ReadonlyMap<Role, LaneMatchup>;
  onAssignRole: (slot: number, role: Role | null) => void;
}) {
  const picks = picksOf(viewState, side);
  const locked = state.roles[side];
  const isActive = (slot: number) => step?.side === side && step.slot === slot;

  return (
    <section
      aria-label={`${SIDE_LABEL[side]} team`}
      className={`flex min-h-0 flex-col gap-2 rounded-lg border p-2 ${SIDE_STYLE[side]}`}
    >
      <h2
        className={`shrink-0 text-xs font-semibold uppercase tracking-wide ${SIDE_TITLE[side]}`}
      >
        {SIDE_LABEL[side]} team
      </h2>

      <ul
        aria-label={`${SIDE_LABEL[side]} picks`}
        className="flex min-h-0 flex-1 flex-col gap-1.5"
      >
        {picks.map((pick) => {
          const champion = pick.championId === null ? undefined : byId.get(pick.championId);
          const label = `${SIDE_LABEL[side]} pick ${pick.slot + 1}`;
          return (
            <li
              key={pick.slot}
              aria-label={`${label}: ${champion?.name ?? "empty"}`}
              className={`flex min-h-14 flex-1 items-center gap-2 rounded-md bg-black/20 px-2 lg:max-h-24 ${
                isActive(pick.slot) ? "ring-2 ring-amber-300" : "ring-1 ring-white/10"
              }`}
            >
              <div className="flex h-10 w-10 shrink-0 items-center justify-center overflow-hidden rounded bg-black/30 text-xs text-slate-600 ring-1 ring-white/10">
                {champion ? (
                  <Image
                    src={champion.image_url}
                    alt=""
                    width={40}
                    height={40}
                    className="h-10 w-10"
                  />
                ) : (
                  <span aria-hidden="true">{pick.slot + 1}</span>
                )}
              </div>
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm text-slate-200">
                  {champion?.name ?? <span className="text-slate-500">Pick {pick.slot + 1}</span>}
                </p>
                {champion && (
                  <p className="flex items-center gap-1 truncate text-xs text-slate-400">
                    {pick.role ? ROLE_LABEL[pick.role] : "No lane yet"}
                    {locked[pick.slot] === null && (
                      <span className="rounded bg-white/10 px-1 text-[10px] uppercase tracking-wide text-slate-300">
                        auto
                      </span>
                    )}
                    {(() => {
                      const lane = pick.role ? lanes.get(pick.role) : undefined;
                      const chip = lane ? chipFor(lane, side) : null;
                      if (!chip) return null;
                      return (
                        <span
                          className={`rounded px-1 text-[10px] ${
                            chip.good
                              ? "bg-emerald-500/20 text-emerald-300"
                              : "bg-red-500/20 text-red-300"
                          } ${chip.major ? "font-bold ring-1 ring-current" : "font-medium"}`}
                          title={chip.good ? "Winning this lane matchup" : "Losing this lane matchup"}
                        >
                          {chip.good ? "▲" : "▼"} {chip.points}
                        </span>
                      );
                    })()}
                  </p>
                )}
              </div>
              {champion && (
                <select
                  aria-label={`${label} lane`}
                  value={locked[pick.slot] ?? ""}
                  onChange={(event) =>
                    onAssignRole(pick.slot, (event.target.value || null) as Role | null)
                  }
                  className="w-[5.5rem] shrink-0 rounded-md border border-white/10 bg-slate-900 px-1.5 py-1 text-xs text-slate-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400"
                >
                  <option value="">Auto</option>
                  {ROLES.map((role) => (
                    <option
                      key={role}
                      value={role}
                      disabled={locked.some((r, slot) => r === role && slot !== pick.slot)}
                    >
                      {ROLE_LABEL[role]}
                    </option>
                  ))}
                </select>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
