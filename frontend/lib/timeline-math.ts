/**
 * Pure helpers mirroring the backend's derived timeline positions (magnetic main track).
 * The backend is the source of truth; this is only for display and preview.
 */

export type ClipLike = {
  id: string;
  asset_id: string;
  in_ms: number;
  out_ms: number;
  volume_db?: number;
  frame_x?: number;
  /** v7: transition from the clip before; the two overlap for its duration */
  transition_in?: { kind: string; duration_ms: number } | null;
};

export type PlacedClip<C extends ClipLike = ClipLike> = {
  index: number;
  clip: C;
  start: number; // timeline ms
  end: number; // timeline ms
};

/** Each clip starts where the one before ends, minus its transition (as the backend). */
export function placeClips<C extends ClipLike>(clips: readonly C[]): PlacedClip<C>[] {
  let end = 0;
  return clips.map((clip, index) => {
    const start = end - (index && clip.transition_in ? clip.transition_in.duration_ms : 0);
    end = start + clip.out_ms - clip.in_ms;
    return { index, clip, start, end };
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

// ---------------------------------------------------------------- zoom (px per second, log scale)

export const ZOOM_MIN = 0.2;
export const ZOOM_MAX = 400;
export const ZOOM_STEP = 1.5;

export function clampZoom(pxPerSec: number): number {
  return clamp(pxPerSec, ZOOM_MIN, ZOOM_MAX);
}

/** px/s → slider position 0..1000 (logarithmic, so long and short videos both get fine control) */
export function zoomToSlider(pxPerSec: number): number {
  return (1000 * Math.log(clampZoom(pxPerSec) / ZOOM_MIN)) / Math.log(ZOOM_MAX / ZOOM_MIN);
}

export function sliderToZoom(pos: number): number {
  return clampZoom(ZOOM_MIN * Math.pow(ZOOM_MAX / ZOOM_MIN, clamp(pos, 0, 1000) / 1000));
}

/** Zoom that shows `durationMs` within `widthPx` (with a little margin). */
export function fitZoom(durationMs: number, widthPx: number): number {
  if (durationMs <= 0 || widthPx <= 0) return 60;
  return clampZoom(((widthPx - 40) * 1000) / durationMs);
}

// ---------------------------------------------------------------- filmstrip

export type ThumbSheet = {
  interval_ms: number;
  count: number;
  cols: number;
  rows: number;
  tile_width: number;
  tile_height: number;
};

/**
 * Tiles to draw on a clip: tile j sits at `left` px inside the clip and shows sprite frame
 * `k` (the source frame nearest to the tile's centre). Capped to keep the DOM small.
 */
export function filmstripTiles(
  clip: ClipLike,
  pxPerMs: number,
  sheet: ThumbSheet,
  tileHeightPx: number,
  maxTiles = 300,
): { left: number; k: number; width: number }[] {
  const width = (tileHeightPx * sheet.tile_width) / sheet.tile_height;
  const clipPx = (clip.out_ms - clip.in_ms) * pxPerMs;
  const n = Math.min(maxTiles, Math.ceil(clipPx / width));
  const out: { left: number; k: number; width: number }[] = [];
  for (let j = 0; j < n; j++) {
    const centreMs = clip.in_ms + (j * width + width / 2) / pxPerMs;
    const k = clamp(Math.round(centreMs / sheet.interval_ms), 0, sheet.count - 1);
    out.push({ left: j * width, k, width });
  }
  return out;
}

// ---------------------------------------------------------------- audio (mirrors backend app/render/audio.py)

export type Interval = [number, number];
export const DUCK_MERGE_GAP_MS = 400;

export function dbToGain(db: number): number {
  return Math.pow(10, db / 20);
}

/** Speech intervals in TIMELINE ms from per-asset speech (source ms). */
export function timelineSpeech(
  placed: readonly PlacedClip[],
  speechByAsset: (assetId: string) => readonly (readonly [number, number])[] | undefined,
): Interval[] {
  const out: Interval[] = [];
  for (const p of placed) {
    for (const [s0, e0] of speechByAsset(p.clip.asset_id) ?? []) {
      const s = Math.max(s0, p.clip.in_ms);
      const e = Math.min(e0, p.clip.out_ms);
      if (e > s) out.push([p.start + s - p.clip.in_ms, p.start + e - p.clip.in_ms]);
    }
  }
  return out;
}

export function duckIntervals(speech: readonly Interval[], fadeMs: number): Interval[] {
  const gap = Math.max(DUCK_MERGE_GAP_MS, 2 * fadeMs);
  const out: Interval[] = [];
  for (const [s, e] of [...speech].sort((a, b) => a[0] - b[0])) {
    const last = out[out.length - 1];
    if (last && s - last[1] <= gap) last[1] = Math.max(last[1], e);
    else out.push([s, e]);
  }
  return out;
}

/** Linear gain of a ducked track at timeline time t. */
export function duckGain(tMs: number, held: readonly Interval[], underDb: number, fadeMs: number): number {
  const f = Math.max(fadeMs, 1);
  let w = 0;
  for (const [a, b] of held) w += clamp((tMs - (a - f)) / f, 0, 1) * clamp((b + f - tMs) / f, 0, 1);
  return 1 - (1 - dbToGain(underDb)) * Math.min(w, 1);
}

/** Fade gain of an item at `offsetMs` inside it. */
export function fadeGain(offsetMs: number, durMs: number, fadeInMs: number, fadeOutMs: number): number {
  let g = 1;
  if (fadeInMs > 0) g = Math.min(g, clamp(offsetMs / fadeInMs, 0, 1));
  if (fadeOutMs > 0) g = Math.min(g, clamp((durMs - offsetMs) / fadeOutMs, 0, 1));
  return g;
}

export type ItemPlacement = {
  start_ms?: number | null;
  anchor?: { clip_id: string; offset_ms: number } | null;
};

/** Timeline position of a track item: absolute, or anchored to a main-track clip. */
export function itemStart(item: ItemPlacement, placed: readonly PlacedClip[]): number {
  if (item.anchor) {
    const host = placed.find((p) => p.clip.id === item.anchor!.clip_id);
    return (host?.start ?? 0) + item.anchor.offset_ms;
  }
  return item.start_ms ?? 0;
}

// ---------------------------------------------------------------- transcript

export type TranscriptWordLike = { start_ms: number; end_ms: number; text: string };
export type TranscriptSegmentLike = {
  start_ms: number;
  end_ms: number;
  text: string;
  words: readonly TranscriptWordLike[];
};

/** A word placed on the timeline (ms). */
export type TimelineWord = { text: string; start: number; end: number };

/** Part of one transcript segment that is still on the timeline, inside one clip. */
export type TranscriptLine = {
  key: string;
  clipId: string;
  start: number;
  end: number;
  words: TimelineWord[];
  /** Something was cut out right before this line (source jumps at the clip boundary). */
  cutBefore: boolean;
};

/**
 * Transcript (source time, per asset) → lines in timeline order, keeping only the words still
 * on the timeline. A word is kept when its midpoint lies inside the clip's source range.
 * A segment without word timings is treated as one word.
 */
export function timelineTranscript(
  placed: readonly PlacedClip[],
  segmentsByAsset: (assetId: string) => readonly TranscriptSegmentLike[] | undefined,
): TranscriptLine[] {
  const out: TranscriptLine[] = [];
  let prev: ClipLike | undefined;
  for (const p of placed) {
    const { in_ms, out_ms } = p.clip;
    const jump = prev !== undefined && (prev.asset_id !== p.clip.asset_id || prev.out_ms !== in_ms);
    let first = true;
    const segs = segmentsByAsset(p.clip.asset_id) ?? [];
    segs.forEach((seg, si) => {
      if (seg.end_ms <= in_ms || seg.start_ms >= out_ms) return;
      const src = seg.words.length ? seg.words : [{ start_ms: seg.start_ms, end_ms: seg.end_ms, text: seg.text }];
      const words: TimelineWord[] = [];
      for (const w of src) {
        const mid = (w.start_ms + w.end_ms) / 2;
        if (mid < in_ms || mid >= out_ms) continue;
        words.push({
          text: w.text,
          start: p.start + Math.max(w.start_ms, in_ms) - in_ms,
          end: p.start + Math.min(w.end_ms, out_ms) - in_ms,
        });
      }
      splitWords(words).forEach((chunk, k) => {
        out.push({
          key: `${p.clip.id}:${si}:${k}`,
          clipId: p.clip.id,
          start: chunk[0].start,
          end: chunk[chunk.length - 1].end,
          words: chunk,
          cutBefore: first && jump,
        });
        first = false;
      });
    });
    prev = p.clip;
  }
  return out;
}

/** Display-only line breaking (the stored transcript is unchanged). */
export const LINE_GAP_MS = 700;
export const LINE_MAX_MS = 12_000;
export const LINE_MAX_CHARS = 80;

/**
 * Split one segment's words into readable lines: at a pause >= LINE_GAP_MS, after a word ending
 * a sentence (. ? !), or before a line would exceed LINE_MAX_MS / LINE_MAX_CHARS.
 */
export function splitWords(words: readonly TimelineWord[]): TimelineWord[][] {
  const out: TimelineWord[][] = [];
  let cur: TimelineWord[] = [];
  let chars = 0;
  for (const w of words) {
    const prev = cur[cur.length - 1];
    const brk =
      prev !== undefined &&
      (w.start - prev.end >= LINE_GAP_MS ||
        /[.?!…]\s*$/.test(prev.text) ||
        w.end - cur[0].start > LINE_MAX_MS ||
        chars + w.text.length > LINE_MAX_CHARS);
    if (brk) {
      out.push(cur);
      cur = [];
      chars = 0;
    }
    cur.push(w);
    chars += w.text.length;
  }
  if (cur.length) out.push(cur);
  return out;
}

/** Index of the line being spoken at `ms` (or the last one before it); -1 before the first. */
export function lineAt(lines: readonly TranscriptLine[], ms: number): number {
  let lo = 0;
  let hi = lines.length - 1;
  let ans = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (lines[mid].start <= ms) {
      ans = mid;
      lo = mid + 1;
    } else hi = mid - 1;
  }
  return ans;
}

/** Lower-case and strip diacritics, so "chao" finds "Chào" (Vietnamese đ → d too). */
export function foldText(s: string): string {
  return s.normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/đ/g, "d").replace(/Đ/g, "D").toLowerCase();
}

// ---------------------------------------------------------------- captions (schema v3)

export type CaptionLike = {
  id: string;
  anchor: { clip_id: string; offset_ms: number };
  duration_ms: number;
  text: string;
  words?: readonly { offset_ms: number; duration_ms: number; text: string }[];
};

/** A caption with its timeline span. `end` is cut at the end of the timeline. */
export type PlacedCaption<C extends CaptionLike = CaptionLike> = { caption: C; start: number; end: number };

export function placeCaptions<C extends CaptionLike>(
  captions: readonly C[],
  placed: readonly PlacedClip[],
): PlacedCaption<C>[] {
  const total = totalDuration(placed);
  const starts = new Map(placed.map((p) => [p.clip.id, p.start]));
  const out: PlacedCaption<C>[] = [];
  for (const caption of captions) {
    const host = starts.get(caption.anchor.clip_id);
    if (host === undefined) continue;
    const start = host + caption.anchor.offset_ms;
    const end = Math.min(start + caption.duration_ms, total);
    if (end > start) out.push({ caption, start, end });
  }
  return out.sort((a, b) => a.start - b.start);
}

/** The caption shown at timeline time `ms` (later one wins if they touch). */
export function captionAt<C extends CaptionLike>(
  captions: readonly PlacedCaption<C>[],
  ms: number,
): PlacedCaption<C> | undefined {
  let hit: PlacedCaption<C> | undefined;
  for (const c of captions) {
    if (c.start > ms) break;
    if (ms < c.end) hit = c;
  }
  return hit;
}

// ---------------------------------------------------------------- trimming secondary items (E4)

export type EdgeSide = "start" | "end";

/** What a secondary-track item looks like after dragging one edge by `deltaMs`. */
export type ItemTrim = { start: number; in_ms: number; out_ms: number };

/**
 * Drag an item's edge. The END edge changes where it stops; the START edge changes where it
 * starts while its end stays put (the source in-point moves along, except for stills, which
 * have no "content" to slide). Clamped to the source (0 .. assetDurationMs), to timeline
 * time >= 0 and to a minimum length.
 */
export function trimItemEdge(
  item: { in_ms: number; out_ms: number },
  start: number,
  side: EdgeSide,
  deltaMs: number,
  assetDurationMs: number,
  minMs: number,
  still: boolean,
): ItemTrim {
  const len = item.out_ms - item.in_ms;
  if (side === "end") {
    const out = clamp(Math.round(item.out_ms + deltaMs), item.in_ms + minMs, assetDurationMs);
    return { start, in_ms: item.in_ms, out_ms: out };
  }
  // start edge: the end stays where it is
  const lo = still ? -start : Math.max(-start, -item.in_ms); // can't go before 0 / before the source
  const d = clamp(Math.round(deltaMs), lo, len - minMs);
  if (still) return { start: start + d, in_ms: item.in_ms, out_ms: item.out_ms - d };
  return { start: start + d, in_ms: item.in_ms + d, out_ms: item.out_ms };
}

/** Same for things that only have a duration (titles, captions). */
export function trimSpanEdge(start: number, duration: number, side: EdgeSide, deltaMs: number, minMs: number) {
  if (side === "end") return { start, duration: Math.max(minMs, Math.round(duration + deltaMs)) };
  const d = clamp(Math.round(deltaMs), -start, duration - minMs);
  return { start: start + d, duration: duration - d };
}
