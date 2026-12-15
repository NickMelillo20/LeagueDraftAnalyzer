import { DraftBoard } from "@/components/draft/DraftBoard";
import { type ChampionsResult, type EngineFailure, getChampions } from "@/lib/engine";

/**
 * Async Server Component: fetches the champion list on the server (so ENGINE_URL
 * never reaches the browser) and hands plain data to the view below.
 */
export async function ChampionSection() {
  return <ChampionSectionView result={await getChampions()} />;
}

/**
 * Pure presentational half: decides what to show for each result. Kept separate from
 * the fetching so every state (ok, empty, offline, database error) is easy to test.
 */
export function ChampionSectionView({ result }: { result: ChampionsResult }) {
  if (!result.ok) {
    return (
      <Notice title="Can't load champions">
        {result.failure.reason}. {adviceFor(result.failure)}
      </Notice>
    );
  }

  const { patch, champions } = result.data;
  if (patch === null || champions.length === 0) {
    return (
      <Notice title="No champion data yet">
        From the <code>engine</code> folder, run this once and then refresh
        (<code>start.cmd</code> does it automatically):
        <pre className="mt-2 rounded bg-black/40 px-3 py-2 font-mono text-xs text-slate-200">
          uv run python -m engine.ingest.ddragon
        </pre>
      </Notice>
    );
  }

  return (
    <div className="h-full min-h-0">
      <DraftBoard champions={champions} patch={patch} />
    </div>
  );
}

function adviceFor(failure: EngineFailure): React.ReactNode {
  switch (failure.kind) {
    case "offline":
    case "timeout":
      return (
        <>
          Start the app with <code>start.cmd</code>, then refresh.
        </>
      );
    case "server_error":
      return "Check that Docker Desktop and the PostgreSQL container are running, then refresh.";
    default:
      return "Check the LDA Engine window for errors, then refresh.";
  }
}

/** A compact card centred in the area the layout gives us, so it never forces a scroll. */
function Notice({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="flex h-full min-h-0 items-center justify-center p-2">
      <div
        role="alert"
        className="max-w-md rounded-lg border border-white/10 bg-white/5 p-4 text-sm text-slate-300"
      >
        <h2 className="mb-1 font-semibold text-slate-100">{title}</h2>
        <div>{children}</div>
      </div>
    </div>
  );
}

/** Placeholder shown while the champion list streams in. Fills the area, never scrolls. */
export function ChampionSectionSkeleton() {
  return (
    <div aria-hidden className="flex h-full min-h-0 flex-col gap-2 overflow-hidden">
      <div className="h-8 w-full max-w-sm shrink-0 animate-pulse rounded-md bg-white/5" />
      <div className="grid min-h-0 flex-1 grid-cols-[repeat(auto-fill,minmax(64px,1fr))] content-start gap-0.5 overflow-hidden">
        {Array.from({ length: 60 }, (_, i) => (
          <div key={i} className="flex flex-col items-center gap-1 p-1">
            <div className="size-11 animate-pulse rounded-md bg-white/5" />
            <div className="h-2.5 w-9 animate-pulse rounded bg-white/5" />
          </div>
        ))}
      </div>
    </div>
  );
}
