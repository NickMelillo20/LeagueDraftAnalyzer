import Image from "next/image";

import type { Champion } from "@/lib/engine";

type Props = {
  champion: Champion;
  /** When given, the tile becomes a button that calls this with the champion. */
  onSelect?: (champion: Champion) => void;
  /** Greys the tile out and blocks selection (e.g. already picked or banned). */
  disabled?: boolean;
};

/** One compact portrait + name. Display only, unless onSelect makes it a button. */
export function ChampionTile({ champion, onSelect, disabled = false }: Props) {
  const tooltip = `${champion.name}, ${champion.title}`;
  // alt="" because the name is already visible text below: a screen reader would
  // otherwise read it twice.
  const content = (
    <>
      <Image
        src={champion.image_url}
        alt=""
        width={44}
        height={44}
        className="size-11 rounded-md ring-1 ring-white/10"
      />
      <span data-champion-name className="w-full truncate text-[11px] leading-tight text-slate-300">
        {champion.name}
      </span>
      {/* The title ("the Darkin Blade") for screen readers, which can't see tooltips. */}
      <span className="sr-only">, {champion.title}</span>
    </>
  );

  if (!onSelect) {
    return (
      <li
        title={tooltip}
        className="flex flex-col items-center gap-0.5 rounded-md p-1 text-center transition-colors hover:bg-white/5"
      >
        {content}
      </li>
    );
  }

  return (
    <li className="flex">
      <button
        type="button"
        disabled={disabled}
        title={tooltip}
        onClick={() => onSelect(champion)}
        className="flex w-full flex-col items-center gap-0.5 rounded-md p-1 text-center transition-colors hover:bg-white/5 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400 disabled:cursor-not-allowed disabled:opacity-35 disabled:grayscale disabled:hover:bg-transparent"
      >
        {content}
      </button>
    </li>
  );
}
