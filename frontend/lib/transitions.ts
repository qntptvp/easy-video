/** v7 transitions between main clips (docs/editor-next-proposal.md A1): names, limits, and how
 * the preview draws them. The render (FFmpeg xfade) is exact; the preview is close to it. */
import type { Schemas } from "@/lib/api";

export type TransitionKind = Schemas["Transition"]["kind"];
export type Transition = Schemas["Transition"];

export const TRANSITIONS: readonly { kind: TransitionKind; label: string; hint: string }[] = [
  { kind: "dissolve", label: "Hoà", hint: "Cảnh sau hiện dần lên cảnh trước" },
  { kind: "dip_black", label: "Qua màn đen", hint: "Tối dần rồi sáng dần" },
  { kind: "dip_white", label: "Qua màn trắng", hint: "Loé trắng giữa hai cảnh" },
  { kind: "slide_left", label: "Trượt sang trái", hint: "Cảnh sau đẩy cảnh trước sang trái" },
  { kind: "slide_right", label: "Trượt sang phải", hint: "Cảnh sau đẩy cảnh trước sang phải" },
  { kind: "slide_up", label: "Trượt lên", hint: "Cảnh sau đẩy cảnh trước lên trên" },
  { kind: "wipe", label: "Quét", hint: "Một đường quét ngang thay cảnh" },
  { kind: "zoom", label: "Phóng", hint: "Cảnh trước phóng to rồi mờ đi" },
];

export const TRANSITION_LABEL = Object.fromEntries(TRANSITIONS.map((t) => [t.kind, t.label])) as Record<
  TransitionKind,
  string
>;

export const TRANSITION_MIN_MS = 100;
export const TRANSITION_MAX_MS = 2000;
export const TRANSITION_DEFAULT_MS = 500;

type Span = { in_ms: number; out_ms: number };

/** Longest transition between two clips: at most half of the shorter one (as the backend). */
export function maxTransitionMs(prev: Span, clip: Span): number {
  return Math.min(
    TRANSITION_MAX_MS,
    Math.floor((prev.out_ms - prev.in_ms) / 2),
    Math.floor((clip.out_ms - clip.in_ms) / 2),
  );
}

/** A default length that fits: 500 ms, or less between short clips; null when none fits. */
export function fittingDuration(prev: Span, clip: Span): number | null {
  const cap = maxTransitionMs(prev, clip);
  return cap < TRANSITION_MIN_MS ? null : Math.min(TRANSITION_DEFAULT_MS, cap);
}

export type LayerStyle = { opacity: number; transform: string; filter: string; clipPath: string };
const plain: LayerStyle = { opacity: 1, transform: "", filter: "", clipPath: "" };

/** How the outgoing and incoming pictures look at progress `t` (0..1) of a transition. */
export function transitionStyles(kind: TransitionKind, t: number): { out: LayerStyle; in: LayerStyle } {
  const k = Math.min(1, Math.max(0, t));
  switch (kind) {
    case "dissolve":
      return { out: plain, in: { ...plain, opacity: k } };
    case "dip_black":
    case "dip_white": {
      const f = kind === "dip_black" ? "brightness" : "brightness";
      // first half: the outgoing picture goes to black / white; second half: the new one comes back
      const level = (x: number) => (kind === "dip_black" ? `${f}(${x})` : `${f}(${1 + (1 - x) * 4})`);
      return k < 0.5
        ? { out: { ...plain, filter: level(1 - 2 * k) }, in: { ...plain, opacity: 0 } }
        : { out: { ...plain, opacity: 0 }, in: { ...plain, filter: level(2 * k - 1) } };
    }
    case "slide_left":
      return {
        out: { ...plain, transform: `translateX(${-100 * k}%)` },
        in: { ...plain, transform: `translateX(${100 * (1 - k)}%)` },
      };
    case "slide_right":
      return {
        out: { ...plain, transform: `translateX(${100 * k}%)` },
        in: { ...plain, transform: `translateX(${-100 * (1 - k)}%)` },
      };
    case "slide_up":
      return {
        out: { ...plain, transform: `translateY(${-100 * k}%)` },
        in: { ...plain, transform: `translateY(${100 * (1 - k)}%)` },
      };
    case "wipe":
      return { out: plain, in: { ...plain, clipPath: `inset(0 0 0 ${100 * (1 - k)}%)` } };
    case "zoom":
      return { out: { ...plain, transform: `scale(${1 + k})`, opacity: 1 - k }, in: { ...plain, opacity: k } };
  }
}

export function applyLayer(el: HTMLElement, s: LayerStyle | null): void {
  el.style.opacity = s ? String(s.opacity) : "";
  el.style.transform = s?.transform ?? "";
  el.style.filter = s?.filter ?? "";
  el.style.clipPath = s?.clipPath ?? "";
}
