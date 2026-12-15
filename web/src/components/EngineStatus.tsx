import { getEngineStatus } from "@/lib/engine";

/**
 * Async Server Component: fetches on the server, sends only HTML to the browser.
 * The page wraps it in <Suspense>, so the rest of the page renders immediately
 * and this badge streams in when the engine answers.
 */
export async function EngineStatus() {
  const status = await getEngineStatus();

  if (!status.reachable) {
    const offline = status.failure.kind === "offline" || status.failure.kind === "timeout";
    return (
      <StatusBadge
        tone="bad"
        label={offline ? `Engine offline: ${status.reason}` : `Engine problem: ${status.reason}`}
      />
    );
  }
  if (status.health.database !== "ok") {
    return <StatusBadge tone="warn" label="Engine online, database unavailable" />;
  }
  return <StatusBadge tone="good" label="Engine and database online" />;
}

const TONE_CLASSES = {
  good: "bg-emerald-500/15 text-emerald-300 ring-emerald-500/30",
  warn: "bg-amber-500/15 text-amber-300 ring-amber-500/30",
  bad: "bg-rose-500/15 text-rose-300 ring-rose-500/30",
  pending: "bg-slate-500/15 text-slate-300 ring-slate-500/30",
} as const;

const DOT_CLASSES = {
  good: "bg-emerald-400",
  warn: "bg-amber-300",
  bad: "bg-rose-400",
  pending: "bg-slate-400",
} as const;

// Compact on purpose: it lives in the slim header. A long message is truncated visually
// but stays fully readable through the title tooltip and to screen readers.
export function StatusBadge({
  tone,
  label,
}: {
  tone: keyof typeof TONE_CLASSES;
  label: string;
}) {
  return (
    <span
      role="status"
      title={label}
      className={`inline-flex max-w-[60vw] items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs ring-1 ${TONE_CLASSES[tone]}`}
    >
      <span aria-hidden="true" className={`h-1.5 w-1.5 shrink-0 rounded-full ${DOT_CLASSES[tone]}`} />
      <span className="truncate">{label}</span>
    </span>
  );
}
