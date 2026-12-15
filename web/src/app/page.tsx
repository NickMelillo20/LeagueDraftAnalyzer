import { Suspense } from "react";

import {
  ChampionSection,
  ChampionSectionSkeleton,
} from "@/components/champions/ChampionSection";
import { DataBanner } from "@/components/DataBanner";
import { EngineStatus, StatusBadge } from "@/components/EngineStatus";

// Static shell (header, layout) is prerendered; the two dynamic parts stream in
// inside their own <Suspense> boundaries, so neither blocks the other.
//
// On desktop (lg and up) the page is exactly one viewport tall and never scrolls: the
// header stays slim and <main> takes the rest, so the draft board can fill it. Below lg
// the layout stacks and the page scrolls normally.
export default function HomePage() {
  return (
    <div className="relative flex min-h-dvh flex-col lg:h-dvh lg:overflow-hidden">
      <header className="flex shrink-0 items-center justify-between gap-3 border-b border-white/10 px-3 py-1.5">
        <h1 className="shrink-0 text-sm font-semibold tracking-tight">League Draft Analyzer</h1>
        <Suspense fallback={null}>
          <DataBanner />
        </Suspense>
        <Suspense fallback={<StatusBadge tone="pending" label="Checking engine…" />}>
          <EngineStatus />
        </Suspense>
      </header>
      <main className="mx-auto flex min-h-0 w-full max-w-[2200px] flex-1 flex-col p-2">
        <Suspense fallback={<ChampionSectionSkeleton />}>
          <ChampionSection />
        </Suspense>
      </main>
    </div>
  );
}
