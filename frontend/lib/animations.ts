/** v7 animations in and out (E5d): texts and pictures on a video track. The same numbers as
 * the render (backend app/render/captions.py SLIDE / SCALE_FROM, plan.py ITEM_SLIDE). */
import type { Schemas } from "@/lib/api";

export type Animation = Schemas["Animation"];
export type AnimationKind = Animation["kind"];

export const TEXT_ANIMATIONS: readonly { kind: AnimationKind; label: string }[] = [
  { kind: "fade", label: "Hiện dần" },
  { kind: "pop", label: "Bật lên" },
  { kind: "zoom_in", label: "Thu vào" },
  { kind: "slide_up", label: "Trượt lên" },
  { kind: "slide_down", label: "Trượt xuống" },
  { kind: "slide_left", label: "Trượt sang trái" },
  { kind: "slide_right", label: "Trượt sang phải" },
];
/** Pictures (b-roll, overlays): no size change. */
export const ITEM_ANIMATIONS = TEXT_ANIMATIONS.filter((a) => a.kind !== "pop" && a.kind !== "zoom_in");
export const ANIMATION_DEFAULT_MS = 400;

const SLIDE: Partial<Record<AnimationKind, [number, number]>> = {
  slide_up: [0, 1],
  slide_down: [0, -1],
  slide_left: [1, 0],
  slide_right: [-1, 0],
};
const SCALE_FROM: Partial<Record<AnimationKind, number>> = { pop: 0.7, zoom_in: 1.6 };

/** How far a slide travels, as fractions of the frame (x, y). */
export const REACH = { text: [0.12, 0.08], overlay: [0.15, 0.15], cutaway: [1, 1] } as const;

export type AnimState = { alpha: number; dx: number; dy: number; scale: number };
const STILL: AnimState = { alpha: 1, dx: 0, dy: 0, scale: 1 };

type Animated = { animation_in?: Animation | null; animation_out?: Animation | null };

/** Where an animated element is at `offsetMs` of its `durMs`. Each animation lasts at most half
 * of the element; it fades as it moves (as the render). */
export function animState(el: Animated, offsetMs: number, durMs: number, reach: readonly [number, number]): AnimState {
  const half = durMs / 2;
  const ain = el.animation_in ?? null;
  const aout = el.animation_out ?? null;
  if (!ain && !aout) return STILL;
  const s = { ...STILL };
  const apply = (an: Animation, k: number) => {
    // k: 0 = fully away, 1 = in place
    s.alpha *= k;
    const sl = SLIDE[an.kind];
    if (sl) {
      s.dx += sl[0] * reach[0] * (1 - k);
      s.dy += sl[1] * reach[1] * (1 - k);
    }
    const sc = SCALE_FROM[an.kind];
    if (sc) s.scale *= sc + (1 - sc) * k;
  };
  if (ain) {
    const d = Math.min(ain.duration_ms, half);
    if (d > 0 && offsetMs < d) apply(ain, Math.max(0, offsetMs / d));
  }
  if (aout) {
    const d = Math.min(aout.duration_ms, half);
    const left = durMs - offsetMs;
    if (d > 0 && left < d) apply(aout, Math.max(0, left / d));
  }
  return s;
}

export const isAnimated = (el: Animated) => !!(el.animation_in || el.animation_out);
