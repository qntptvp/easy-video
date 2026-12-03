/**
 * Geometry for dragging free elements (overlays, text) on the preview frame. Pure.
 * Positions are fractions of the frame (x right, y down); angles are degrees, clockwise.
 */

export type Pt = { x: number; y: number };

export const SNAP_DEG = 15;

/** Normalise to (-180, 180]. */
export function normAngle(deg: number): number {
  let a = ((deg % 360) + 360) % 360;
  if (a > 180) a -= 360;
  return Math.round(a * 10) / 10;
}

/**
 * New rotation when the rotate knob is dragged from `start` to `now` around `centre` (pixels).
 * Clockwise in screen coordinates (y down). `snap` rounds to SNAP_DEG steps.
 */
export function dragRotation(centre: Pt, start: Pt, now: Pt, base: number, snap: boolean): number {
  const a0 = Math.atan2(start.y - centre.y, start.x - centre.x);
  const a1 = Math.atan2(now.y - centre.y, now.x - centre.x);
  let deg = base + ((a1 - a0) * 180) / Math.PI;
  if (snap) deg = Math.round(deg / SNAP_DEG) * SNAP_DEG;
  return normAngle(deg);
}

/**
 * Size factor when the resize handle is dragged from `start` to `now`: the ratio of the
 * distances to the centre, so it works the same whatever the element's rotation.
 */
export function dragScale(centre: Pt, start: Pt, now: Pt, min = 0.05, max = 20): number {
  const d0 = Math.hypot(start.x - centre.x, start.y - centre.y);
  const d1 = Math.hypot(now.x - centre.x, now.y - centre.y);
  if (d0 < 1) return 1;
  return Math.min(max, Math.max(min, d1 / d0));
}

/** New centre (frame fractions) after moving by (dx, dy) pixels in a w×h frame; kept so the
 * centre stays within half a frame outside the edges (like the backend's limits). */
export function dragMove(base: Pt, dxPx: number, dyPx: number, w: number, h: number): Pt {
  const lim = (v: number) => Math.min(1.5, Math.max(-0.5, v));
  const r3 = (v: number) => Math.round(v * 1000) / 1000;
  return { x: r3(lim(base.x + dxPx / w)), y: r3(lim(base.y + dyPx / h)) };
}

/**
 * New box width (frame fractions) when a side handle is dragged from `start` to `now` (pixels):
 * the ratio of the distances to the centre along the element's own x axis (rotated `rotation`
 * degrees clockwise), so both sides move and the centre stays put.
 */
export function dragWidth(centre: Pt, start: Pt, now: Pt, rotation: number, base: number, min = 0.05, max = 1): number {
  const a = (rotation * Math.PI) / 180;
  const along = (p: Pt) => Math.abs((p.x - centre.x) * Math.cos(a) + (p.y - centre.y) * Math.sin(a));
  const d0 = along(start);
  if (d0 < 1) return base;
  const w = Math.min(max, Math.max(min, (base * along(now)) / d0));
  return Math.round(w * 1000) / 1000;
}
