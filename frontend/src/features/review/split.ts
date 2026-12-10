// How the text and its rendered view share the width: `split` is the share of the text in
// percent; 0 shows only the view, 100 only the text.

export const SPLIT_DEFAULT = 55;
export const SPLIT_KEY = "lifeos.review.split";
const SNAP = 12; // closer than this to an edge: that side is hidden

export type SplitMode = "text" | "split" | "view";

/** A dragged position, kept inside the area. */
export const clampSplit = (percent: number): number =>
  Number.isFinite(percent) ? Math.min(100, Math.max(0, Math.round(percent * 10) / 10)) : SPLIT_DEFAULT;

/** Where a drag ends: near an edge it snaps there, so one side fills the area. */
export function snapSplit(percent: number): number {
  const p = clampSplit(percent);
  if (p < SNAP) return 0;
  if (p > 100 - SNAP) return 100;
  return p;
}

export const splitMode = (split: number): SplitMode => (split <= 0 ? "view" : split >= 100 ? "text" : "split");

/** The split a mode button asks for; "split" returns to the last two-sided position. */
export function splitFor(mode: SplitMode, last: number): number {
  if (mode === "text") return 100;
  if (mode === "view") return 0;
  return last > 0 && last < 100 ? last : SPLIT_DEFAULT;
}

/** The share of the text for a pointer at `x` in an area from `left` with `width`. */
export const splitAt = (x: number, left: number, width: number): number =>
  width > 0 ? clampSplit(((x - left) / width) * 100) : SPLIT_DEFAULT;

type Stored = { split: number; last: number };

export function loadSplit(storage: Pick<Storage, "getItem"> | undefined): Stored {
  try {
    const data = JSON.parse(storage?.getItem(SPLIT_KEY) ?? "null") as Partial<Stored> | null;
    if (data && typeof data.split === "number") {
      const last = typeof data.last === "number" ? clampSplit(data.last) : SPLIT_DEFAULT;
      return { split: snapSplit(data.split), last: last > 0 && last < 100 ? last : SPLIT_DEFAULT };
    }
  } catch {
    // unreadable or blocked storage: the default
  }
  return { split: SPLIT_DEFAULT, last: SPLIT_DEFAULT };
}

export function saveSplit(storage: Pick<Storage, "setItem"> | undefined, value: Stored): void {
  try {
    storage?.setItem(SPLIT_KEY, JSON.stringify(value));
  } catch {
    // private mode: the position just is not remembered
  }
}
