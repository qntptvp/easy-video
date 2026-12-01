/** v7 clip effects (E5c, docs/editor-next-proposal.md A2): colour, blur, vignette, slow zoom.
 * Presets only fill in values; the timeline stores the values. The preview draws them with
 * CSS (close to the FFmpeg render, not pixel-exact). */
import type { Schemas } from "@/lib/api";

export type ClipEffects = Schemas["ClipEffects"];
export type ColorFx = Schemas["ColorFx"];
export type SlowZoom = Schemas["SlowZoom"];

export const NEUTRAL_COLOR: Required<ColorFx> = { brightness: 0, contrast: 1, saturation: 1, warmth: 0 };

export const COLOR_PRESETS: readonly { key: string; label: string; color: Required<ColorFx>; vignette?: number }[] = [
  { key: "warm", label: "Ấm", color: { ...NEUTRAL_COLOR, warmth: 0.5, saturation: 1.1 } },
  { key: "cool", label: "Lạnh", color: { ...NEUTRAL_COLOR, warmth: -0.5 } },
  { key: "vivid", label: "Rực", color: { ...NEUTRAL_COLOR, saturation: 1.5, contrast: 1.1 } },
  { key: "soft", label: "Nhạt", color: { ...NEUTRAL_COLOR, saturation: 0.7, contrast: 0.9, brightness: 0.05 } },
  { key: "bw", label: "Đen trắng", color: { ...NEUTRAL_COLOR, saturation: 0, contrast: 1.15 } },
  {
    key: "vintage",
    label: "Cổ điển",
    color: { brightness: 0.03, contrast: 0.9, saturation: 0.6, warmth: 0.6 },
    vignette: 0.5,
  },
  { key: "food", label: "Món ăn", color: { brightness: 0.03, contrast: 1.08, saturation: 1.25, warmth: 0.3 } },
];

export const ZOOM_PRESETS: readonly { key: string; label: string; zoom: Required<SlowZoom> }[] = [
  { key: "in", label: "Phóng vào chậm", zoom: z(1, 1.2, 0.5, 0.5, 0.5, 0.5) },
  { key: "out", label: "Lùi ra chậm", zoom: z(1.2, 1, 0.5, 0.5, 0.5, 0.5) },
  { key: "right", label: "Lia sang phải", zoom: z(1.2, 1.2, 0.3, 0.5, 0.7, 0.5) },
  { key: "left", label: "Lia sang trái", zoom: z(1.2, 1.2, 0.7, 0.5, 0.3, 0.5) },
  { key: "up", label: "Lia lên", zoom: z(1.2, 1.2, 0.5, 0.65, 0.5, 0.35) },
];

function z(a: number, b: number, fx: number, fy: number, tx: number, ty: number): Required<SlowZoom> {
  return { from_scale: a, to_scale: b, from_x: fx, from_y: fy, to_x: tx, to_y: ty };
}

const eq = (a: number, b: number) => Math.abs(a - b) < 1e-6;

/** The preset these values come from, or null (custom / none). */
export function colorPresetOf(fx: ClipEffects | null | undefined): string | null {
  const c = fx?.color;
  if (!c) return null;
  const hit = COLOR_PRESETS.find(
    (p) =>
      eq(p.color.brightness, c.brightness ?? 0) &&
      eq(p.color.contrast, c.contrast ?? 1) &&
      eq(p.color.saturation, c.saturation ?? 1) &&
      eq(p.color.warmth, c.warmth ?? 0),
  );
  return hit?.key ?? "custom";
}

export function zoomPresetOf(fx: ClipEffects | null | undefined): string | null {
  const zz = fx?.zoom;
  if (!zz) return null;
  const hit = ZOOM_PRESETS.find((p) =>
    (Object.keys(p.zoom) as (keyof SlowZoom)[]).every((k) => eq(p.zoom[k], zz[k] ?? p.zoom[k])),
  );
  return hit?.key ?? "custom";
}

/** CSS filter approximating colour and blur (warmth: sepia + hue shift; cold: hue shift). */
export function cssFilter(fx: Partial<ClipEffects> | null | undefined, frameHeightPx: number): string {
  if (!fx) return "";
  const c = { ...NEUTRAL_COLOR, ...(fx.color ?? {}) };
  const parts: string[] = [];
  if (c.brightness) parts.push(`brightness(${1 + c.brightness})`);
  if (c.contrast !== 1) parts.push(`contrast(${c.contrast})`);
  if (c.saturation !== 1) parts.push(`saturate(${c.saturation})`);
  if (c.warmth > 0) parts.push(`sepia(${0.35 * c.warmth})`, `hue-rotate(${-8 * c.warmth}deg)`);
  if (c.warmth < 0) parts.push(`hue-rotate(${-12 * c.warmth}deg)`, `saturate(${1 + 0.1 * c.warmth})`);
  if (fx.blur) parts.push(`blur(${((fx.blur ?? 0) * frameHeightPx) / 90}px)`);
  return parts.join(" ");
}

/** CSS transform of the slow zoom at progress `t` (0..1) of the clip. */
export function zoomTransform(fx: ClipEffects | null | undefined, t: number): string {
  const zz = fx?.zoom;
  if (!zz) return "";
  const k = Math.min(1, Math.max(0, t));
  const lerp = (a: number | undefined, b: number | undefined, d: number) => (a ?? d) + ((b ?? d) - (a ?? d)) * k;
  const s = lerp(zz.from_scale, zz.to_scale, 1);
  const cx = lerp(zz.from_x, zz.to_x, 0.5);
  const cy = lerp(zz.from_y, zz.to_y, 0.5);
  // keep the zoomed view inside the picture, like the render
  const half = 0.5 / s;
  const x = Math.min(1 - half, Math.max(half, cx));
  const y = Math.min(1 - half, Math.max(half, cy));
  const r = (v: number) => Math.round(v * 1000) / 1000;
  return `scale(${r(s)}) translate(${r((0.5 - x) * 100)}%, ${r((0.5 - y) * 100)}%)`;
}
