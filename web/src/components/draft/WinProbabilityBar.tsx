"use client";

import { useEffect, useId, useMemo, useRef, useState } from "react";

import type { DraftState, Side } from "@/lib/draft";
import {
  buildPredictRequest,
  describeAccuracy,
  formatCount,
  formatPercent,
  formatPoints,
  verdict,
} from "@/lib/predict";
import type { ModelInfo, PredictFactor, PredictResponse } from "@/lib/predict";

const DEBOUNCE_MS = 300;
const MAX_FACTORS = 6;

const SIDE_LABEL: Record<Side, string> = { blue: "Blue", red: "Red" };
const SIDE_TEXT: Record<Side, string> = { blue: "text-sky-300", red: "text-rose-300" };
const SIDE_CHIP: Record<Side, string> = {
  blue: "bg-sky-500/15 text-sky-200",
  red: "bg-rose-500/15 text-rose-200",
};

type Load =
  | { status: "idle" }
  | { status: "loading"; previous: PredictResponse | null }
  | { status: "ok"; data: PredictResponse }
  | { status: "error"; message: string };

const HINT = "Assign all five lanes on both teams to see the predicted win chance";

/**
 * Shows the engine's predicted win chance for a finished draft. This component only
 * displays: the probability, the factors behind it and the model's track record are all
 * computed by the engine.
 */
export function WinProbabilityBar({ state }: { state: DraftState }) {
  const [load, setLoad] = useState<Load>({ status: "idle" });

  // The request body as a string: a stable value for the effect to depend on.
  // null until both teams have five champions in five different lanes.
  const body = useMemo(() => {
    const request = buildPredictRequest(state);
    return request ? JSON.stringify(request) : null;
  }, [state]);

  useEffect(() => {
    if (body === null) return;
    const controller = new AbortController();

    const timer = setTimeout(async () => {
      setLoad((prev) => ({
        status: "loading",
        previous: prev.status === "ok" ? prev.data : prev.status === "loading" ? prev.previous : null,
      }));
      try {
        const response = await fetch("/api/predict", {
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
        setLoad({ status: "ok", data: json as PredictResponse });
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

  const ready = body !== null;
  const loading = ready && load.status === "loading";
  const data =
    load.status === "ok" ? load.data : load.status === "loading" ? load.previous : null;

  // The details popover (factors, honest track record, warnings). Never inline, so the
  // strip keeps one fixed height and the page never jumps.
  const [open, setOpen] = useState(false);
  const detailsId = useId();
  const rootRef = useRef<HTMLElement>(null);

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    const onPointerDown = (event: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onPointerDown);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("mousedown", onPointerDown);
    };
  }, [open]);

  const hasDetails = ready && data !== null;
  const showPopover = open && hasDetails;

  return (
    <section
      ref={rootRef}
      aria-label="Win probability"
      className="relative min-h-0 shrink-0"
    >
      <h2 className="sr-only">Predicted win chance</h2>

      {/* One fixed-height row for every state, so nothing moves when the answer arrives. */}
      <div
        aria-live="polite"
        className="flex h-14 items-center gap-3 rounded-md border border-white/10 bg-white/[0.03] px-3"
      >
        {!ready ? (
          <p className="w-full truncate text-center text-sm text-slate-400">{HINT}</p>
        ) : load.status === "error" ? (
          <p
            className="w-full truncate text-center text-sm text-amber-300"
            title={`Win prediction unavailable: ${load.message}`}
          >
            Win prediction unavailable: {load.message}
          </p>
        ) : data === null ? (
          <div className="flex w-full items-center gap-3">
            <div className="h-2.5 flex-1 animate-pulse rounded-full bg-white/10 motion-reduce:animate-none" />
            <p className="shrink-0 text-xs text-slate-400">
              {loading ? "Calculating win chance…" : "The win chance will appear here."}
            </p>
          </div>
        ) : !data.available ? (
          <p className="flex w-full min-w-0 items-baseline gap-2 text-sm">
            <span className="shrink-0 font-semibold text-slate-200">No model yet</span>
            <span className="truncate text-slate-400" title={data.message ?? undefined}>
              {data.message ?? "Collect more matches, then train a model to see predictions here."}
            </span>
          </p>
        ) : (
          <Probability data={data} dimmed={loading} />
        )}

        {hasDetails && (
          <button
            type="button"
            aria-expanded={showPopover}
            aria-controls={detailsId}
            onClick={() => setOpen((value) => !value)}
            className="shrink-0 rounded-md border border-white/10 px-2.5 py-1 text-xs text-slate-200 transition-colors hover:bg-white/5 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400"
          >
            Why?
          </button>
        )}
      </div>

      {showPopover && data && (
        <div
          id={detailsId}
          role="region"
          aria-label="Win chance details"
          className="absolute inset-x-0 top-full z-20 mt-1 max-h-[60vh] overflow-y-auto rounded-md border border-white/10 bg-slate-900 p-3 shadow-xl"
        >
          {!data.available ? (
            <div>
              <p className="text-sm font-semibold text-slate-200">No model yet</p>
              <p className="mt-1 text-sm text-slate-400">
                {data.message ?? "Collect more matches, then train a model to see predictions here."}
              </p>
            </div>
          ) : (
            <>
              {data.warnings.length > 0 && (
                <ul className="flex flex-col gap-1 rounded-md border border-amber-300/20 bg-amber-300/5 p-2 text-xs text-amber-200">
                  {data.warnings.map((warning) => (
                    <li key={warning}>{warning}</li>
                  ))}
                </ul>
              )}
              {data.factors.length > 0 && <Factors factors={data.factors} />}
              {data.model && <TrackRecord model={data.model} />}
            </>
          )}
        </div>
      )}
    </section>
  );
}

/** The short caveats that stay visible next to the number, so it is never shown naked. */
function honestyHints(model: ModelInfo | null): string[] {
  if (!model) return [];
  const hints: string[] = [];
  if (model.test_accuracy_ci_low <= 0.5) hints.push("Not yet clearly better than chance");
  if (model.test_accuracy <= model.baseline_accuracy) hints.push("No better than the simple baseline");
  return hints;
}

function Probability({ data, dimmed }: { data: PredictResponse; dimmed: boolean }) {
  // The engine sends both numbers; the bar is sized from the blue one and the red side
  // fills the remainder, so the two halves always add up to the full width.
  const blue = data.blue_win_probability ?? 0.5;
  const red = data.red_win_probability ?? 1 - blue;
  const bluePercent = Math.min(100, Math.max(0, blue * 100));
  const model = data.model;
  const hints = honestyHints(model);
  const margin = model
    ? Math.round(((model.test_accuracy_ci_high - model.test_accuracy_ci_low) / 2) * 100)
    : 0;

  return (
    <div
      className={`flex min-w-0 flex-1 items-center gap-3 transition-opacity ${dimmed ? "opacity-60" : ""}`}
    >
      <div className="flex w-16 shrink-0 flex-col leading-tight">
        <span className={`text-[10px] uppercase tracking-wide ${SIDE_TEXT.blue}`}>Blue</span>
        <span className="text-xl font-semibold tabular-nums text-slate-100">{formatPercent(blue)}</span>
      </div>

      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <div
          role="img"
          aria-label={`Predicted win chance: Blue ${formatPercent(blue)}, Red ${formatPercent(red)}`}
          className="flex h-2.5 w-full overflow-hidden rounded-full bg-rose-500 ring-1 ring-white/10"
        >
          <div
            className="h-full bg-sky-500 transition-[width] duration-500 ease-out motion-reduce:transition-none"
            style={{ width: `${bluePercent}%` }}
          />
        </div>
        <p className="flex min-w-0 items-center justify-center gap-2 text-[11px] leading-none">
          {model && (
            <span className="shrink-0 text-slate-400">
              tested {formatPercent(model.test_accuracy)} (±{margin})
            </span>
          )}
          {hints.length > 0 && (
            <span className="truncate text-amber-300" title={hints.join(" · ")}>
              {hints.join(" · ")}
            </span>
          )}
        </p>
      </div>

      <div className="flex w-16 shrink-0 flex-col items-end leading-tight">
        <span className={`text-[10px] uppercase tracking-wide ${SIDE_TEXT.red}`}>Red</span>
        <span className="text-xl font-semibold tabular-nums text-slate-100">{formatPercent(red)}</span>
      </div>
    </div>
  );
}

function Factors({ factors }: { factors: PredictFactor[] }) {
  return (
    <div className="mt-3 first:mt-0">
      <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-400">Why</h3>
      <ul aria-label="Factors behind the prediction" className="mt-2 flex flex-col gap-1.5">
        {factors.slice(0, MAX_FACTORS).map((factor) => (
          <li
            key={factor.feature}
            title={factor.detail}
            className="flex items-center gap-3 rounded-md bg-black/20 px-2.5 py-1.5 text-sm ring-1 ring-white/10"
          >
            <span className={`shrink-0 rounded px-1.5 py-0.5 text-[11px] ${SIDE_CHIP[factor.favors]}`}>
              {SIDE_LABEL[factor.favors]}
            </span>
            <span className="min-w-0 flex-1 text-slate-200">
              {factor.label}
              <span className="block text-xs text-slate-400">{factor.detail}</span>
            </span>
            <span className="shrink-0 tabular-nums text-slate-300">
              {formatPoints(factor.points)} pts
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function TrackRecord({ model }: { model: ModelInfo }) {
  return (
    <div className="mt-3 rounded-md border border-white/10 bg-black/20 p-3 text-xs text-slate-300">
      <p>{describeAccuracy(model)}</p>
      <p className="mt-1">{verdict(model)}</p>
      <p className="mt-1 text-slate-400">
        The simple baseline (the team with the stronger champions on paper wins) was right{" "}
        {formatPercent(model.baseline_accuracy)} of the time on the same games. This model is
        trained on {formatCount(model.serving_matches)} ranked games.
      </p>
    </div>
  );
}
