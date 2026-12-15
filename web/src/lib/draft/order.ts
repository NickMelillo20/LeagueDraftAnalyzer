import type { Step } from "./types";

// Ranked solo/duo queue pick order (snake draft): B | R R | B B | R R | B B | R.
// Bans are deliberately not part of this app: the advisor only reasons about picks.
// It is plain data, so another order (e.g. a tournament draft) is just another array.
const SEQUENCE = ["B", "R", "R", "B", "B", "R", "R", "B", "B", "R"] as const;

function build(): readonly Step[] {
  const counts = { blue: 0, red: 0 };
  return SEQUENCE.map((code) => {
    const side = code === "B" ? "blue" : "red";
    return { side, slot: counts[side]++ } satisfies Step;
  });
}

export const DRAFT_ORDER: readonly Step[] = build();
