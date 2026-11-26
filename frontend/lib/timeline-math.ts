/**
 * Pure helpers mirroring the backend's derived timeline positions (magnetic main track).
 * The backend is the source of truth; this is only for display and preview.
 */

export type ClipLike = { id: string; asset_id: string; in_ms: number; out_ms: number };

export type PlacedClip<C extends ClipLike = ClipLike> = {
  index: number;
  clip: C;
  start: number; // timeline ms
  end: number; // timeline ms
};

export function placeClips<C extends ClipLike>(clips: readonly C[]): PlacedClip<C>[] {
  let t = 0;
  return clips.map((clip, index) => {
    const start = t;
    t += clip.out_ms - clip.in_ms;
    return { index, clip, start, end: t };
  });
}

export function totalDuration(placed: readonly PlacedClip[]): number {
  return placed.length ? placed[placed.length - 1].end : 0;
}

/** Clip containing timeline time `ms` (a boundary belongs to the next clip). */
export function clipAt<C extends ClipLike>(placed: readonly PlacedClip<C>[], ms: number): PlacedClip<C> | undefined {
  return placed.find((p) => p.start <= ms && ms < p.end);
}

/** Timeline ms → source ms inside the clip under it. */
export function sourceTimeAt(placed: readonly PlacedClip[], ms: number): number | undefined {
  const p = clipAt(placed, ms);
  return p ? p.clip.in_ms + (ms - p.start) : undefined;
}

export function clamp(v: number, lo: number, hi: number): number {
  return Math.min(hi, Math.max(lo, v));
}

/** 83_456 → "01:23.456" (or "1:01:23.456" past an hour). */
export function formatMs(ms: number): string {
  const sign = ms < 0 ? "-" : "";
  const a = Math.abs(Math.round(ms));
  const h = Math.floor(a / 3_600_000);
  const m = Math.floor((a % 3_600_000) / 60_000);
  const s = Math.floor((a % 60_000) / 1000);
  const r = a % 1000;
  const mm = String(m).padStart(2, "0");
  const ss = String(s).padStart(2, "0");
  const rr = String(r).padStart(3, "0");
  return h ? `${sign}${h}:${mm}:${ss}.${rr}` : `${sign}${mm}:${ss}.${rr}`;
}

/** Duration of one output frame in ms, e.g. 33.37 for 30000/1001. */
export function frameMs(fps: { num: number; den: number }): number {
  return (1000 * fps.den) / fps.num;
}

/** Stable colour per asset id, for clip blocks. */
export function assetColor(assetId: string): string {
  let h = 0;
  for (let i = 0; i < assetId.length; i++) h = (h * 31 + assetId.charCodeAt(i)) >>> 0;
  return `hsl(${h % 360} 55% 42%)`;
}

export type TrimSide = "in" | "out";

/**
 * New source range when dragging a clip edge by `deltaMs` (timeline ms, + = rightwards).
 * Clamped to the asset bounds and to a minimum clip length (one output frame).
 */
export function trimRange(
  clip: ClipLike,
  side: TrimSide,
  deltaMs: number,
  assetDurationMs: number,
  minMs: number,
): { in_ms: number; out_ms: number } {
  const d = Math.round(deltaMs);
  if (side === "in") {
    return { in_ms: clamp(clip.in_ms + d, 0, clip.out_ms - minMs), out_ms: clip.out_ms };
  }
  return { in_ms: clip.in_ms, out_ms: clamp(clip.out_ms + d, clip.in_ms + minMs, assetDurationMs) };
}

/** Placement with one clip's range replaced (live preview while dragging; ripples later clips). */
export function placeWithOverride<C extends ClipLike>(
  clips: readonly C[],
  clipId: string,
  range: { in_ms: number; out_ms: number },
): PlacedClip<C>[] {
  return placeClips(clips.map((c) => (c.id === clipId ? { ...c, ...range } : c)));
}

/**
 * Silent parts of a clip's source range, given the asset's speech segments
 * ([start_ms, end_ms) in source time, sorted). Returned as offsets inside the clip.
 */
export function silentOffsets(clip: ClipLike, speech: readonly (readonly [number, number])[]): [number, number][] {
  const out: [number, number][] = [];
  let cursor = clip.in_ms;
  for (const [s0, e0] of speech) {
    if (e0 <= clip.in_ms) continue;
    if (s0 >= clip.out_ms) break;
    const s = Math.max(s0, clip.in_ms);
    const e = Math.min(e0, clip.out_ms);
    if (s > cursor) out.push([cursor - clip.in_ms, s - clip.in_ms]);
    cursor = Math.max(cursor, e);
  }
  if (cursor < clip.out_ms) out.push([cursor - clip.in_ms, clip.out_ms - clip.in_ms]);
  return out;
}

/** Scene cuts (source ms) that fall strictly inside the clip, as offsets inside the clip. */
export function cutOffsets(clip: ClipLike, cuts: readonly number[]): number[] {
  return cuts.filter((t) => t > clip.in_ms && t < clip.out_ms).map((t) => t - clip.in_ms);
}
