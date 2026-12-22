// The upload form's choices, kept in this browser between visits. Only read
// in the browser: the page is prerendered without them.

import type { Style } from "./api";

export const MAX_FRET_LIMIT = 24; // the API's DEFAULT_MAX_FRET (tab/fretboard.py)

export interface SavedSettings {
  maxFret: number;
  style: Style;
  chords: boolean;
  /** A sound profile stored on the server (decision 037), and the file it came from. */
  profile: { id: string; name: string } | null;
}

export const DEFAULTS: SavedSettings = { maxFret: MAX_FRET_LIMIT, style: "balanced", chords: false, profile: null };

const KEY = "fretly.settings";
const STYLES: readonly Style[] = ["balanced", "open", "lead"];

/** The saved settings, with anything missing or invalid replaced by the default. */
export function loadSettings(storage: Storage = localStorage): SavedSettings {
  let saved: Record<string, unknown> = {};
  try {
    const parsed: unknown = JSON.parse(storage.getItem(KEY) ?? "{}");
    if (parsed && typeof parsed === "object") saved = parsed as Record<string, unknown>;
  } catch {
    // unreadable: use the defaults
  }
  const { maxFret, style, chords, profile } = saved;
  const validProfile =
    profile && typeof profile === "object" && "id" in profile && "name" in profile
    && typeof profile.id === "string" && /^[0-9a-f]{64}$/.test(profile.id) && typeof profile.name === "string";
  return {
    maxFret: Number.isInteger(maxFret) && (maxFret as number) >= 1 && (maxFret as number) <= MAX_FRET_LIMIT
      ? (maxFret as number) : DEFAULTS.maxFret,
    style: STYLES.includes(style as Style) ? (style as Style) : DEFAULTS.style,
    chords: typeof chords === "boolean" ? chords : DEFAULTS.chords,
    profile: validProfile ? { id: profile.id as string, name: profile.name as string } : null,
  };
}

export function saveSettings(settings: SavedSettings, storage: Storage = localStorage): void {
  try {
    storage.setItem(KEY, JSON.stringify(settings));
  } catch {
    // storage full or blocked: the settings just aren't remembered
  }
}
