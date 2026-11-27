/** Number-field helpers (shared `Field` component). Pure. */

export type NumSpec = { min?: number; max?: number; step?: number; decimals?: number };

/** Clamp to [min, max] and round to `decimals` places. */
export function normalizeNum(v: number, s: NumSpec): number {
  let x = v;
  if (s.min !== undefined) x = Math.max(s.min, x);
  if (s.max !== undefined) x = Math.min(s.max, x);
  const k = 10 ** (s.decimals ?? 2);
  return Math.round(x * k) / k;
}

/** Parse typed text: accepts a comma decimal ("1,5"), a leading "+" and the Unicode minus. */
export function parseNum(text: string): number | null {
  const t = text.trim().replace(",", ".").replace("−", "-").replace(/^\+/, "");
  if (!/^-?(\d+\.?\d*|\.\d+)$/.test(t)) return null;
  return Number(t);
}

/** Value after dragging the label by `dxPx` pixels: one step per 4 px (×10 with Shift). */
export function scrubNum(base: number, dxPx: number, s: NumSpec, fast: boolean): number {
  const steps = Math.trunc(dxPx / 4);
  return normalizeNum(base + steps * (s.step ?? 1) * (fast ? 10 : 1), s);
}

/** Value after an arrow key (up = +step, down = −step; ×10 with Shift). */
export function stepNum(base: number, dir: 1 | -1, s: NumSpec, fast: boolean): number {
  return normalizeNum(base + dir * (s.step ?? 1) * (fast ? 10 : 1), s);
}
