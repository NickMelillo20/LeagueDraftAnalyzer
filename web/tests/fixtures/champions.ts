import type { Champion } from "@/lib/engine";

const cdn = (file: string) =>
  `https://ddragon.leagueoflegends.com/cdn/15.24.1/img/champion/${file}`;

/** Mirrors the engine's tests/fixtures/ddragon_champion_sample.json, as /champions returns it. */
export const SAMPLE_CHAMPIONS: Champion[] = [
  { id: 266, slug: "Aatrox", name: "Aatrox", title: "the Darkin Blade", tags: ["Fighter"], image_url: cdn("Aatrox.png"), role_games: {} },
  { id: 96, slug: "KogMaw", name: "Kog'Maw", title: "the Mouth of the Abyss", tags: ["Marksman", "Mage"], image_url: cdn("KogMaw.png"), role_games: {} },
  { id: 20, slug: "Nunu", name: "Nunu & Willump", title: "the Boy and His Yeti", tags: ["Tank", "Mage"], image_url: cdn("Nunu.png"), role_games: {} },
  { id: 62, slug: "MonkeyKing", name: "Wukong", title: "the Monkey King", tags: ["Fighter", "Tank"], image_url: cdn("MonkeyKing.png"), role_games: {} },
];
