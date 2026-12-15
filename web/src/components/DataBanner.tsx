import { getDataSummary } from "@/lib/engine";
import type { DataSummary } from "@/lib/engine";

const number = (n: number) => n.toLocaleString("en-US");
const day = (iso: string) => iso.slice(0, 10);

/**
 * What the numbers in this app are made from, shown in the header so nobody has to guess.
 * Async Server Component: the engine counts, this only formats. The wording is a claim
 * about the data, so it only says what the engine enforces: ranked solo/duo games on the
 * North America server, found through Emerald+ players (the lowest tier it really holds).
 */
export async function DataBanner() {
  const result = await getDataSummary();
  // The engine status badge already explains an offline engine; stay quiet here.
  if (!result.ok) return null;
  return <DataBannerView summary={result.data} />;
}

export function DataBannerView({ summary }: { summary: DataSummary }) {
  if (summary.matches === 0) {
    return (
      <p className="min-w-0 truncate text-xs text-amber-300" title="Run the crawl, then update-data.cmd">
        No match data yet: run the crawl, then update-data.cmd
      </p>
    );
  }

  const tier = summary.lowest_tier ? `${summary.lowest_tier}+` : "Ranked";
  const range =
    summary.first_game && summary.last_game
      ? `Games from ${day(summary.first_game)} to ${day(summary.last_game)}. `
      : "";
  const ignored =
    summary.ignored_matches > 0
      ? ` ${number(summary.ignored_matches)} stored matches are ignored (not NA ranked solo).`
      : "";
  const title = `${range}Only ranked solo/duo games on Summoner's Rift, North America, found through ${tier} players.${ignored}`;

  return (
    <p
      aria-label="Data behind the numbers"
      title={title}
      className="flex min-w-0 flex-wrap items-center justify-center gap-x-2 gap-y-0.5 text-xs text-slate-400"
    >
      <Chip>NA</Chip>
      <Chip>{tier}</Chip>
      <Chip>Ranked solo/duo</Chip>
      <span className="text-slate-200">
        <strong className="font-semibold">{number(summary.matches)}</strong> matches
      </span>
      <span aria-hidden="true">·</span>
      <span className="text-slate-200">
        <strong className="font-semibold">{number(summary.players)}</strong> players
      </span>
      {summary.newest_patch && (
        <>
          <span aria-hidden="true">·</span>
          <span>
            Patch {summary.newest_patch}:{" "}
            <strong className="font-semibold text-slate-200">
              {number(summary.newest_patch_matches)}
            </strong>{" "}
            games
          </span>
        </>
      )}
    </p>
  );
}

function Chip({ children }: { children: React.ReactNode }) {
  return (
    <span className="rounded-full bg-sky-500/15 px-2 py-0.5 font-medium text-sky-300 ring-1 ring-sky-500/30">
      {children}
    </span>
  );
}
