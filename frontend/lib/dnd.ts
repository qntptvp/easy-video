/** Drag and drop from the library to the timeline and the preview. Pure helpers. */

import type { PlacedClip } from "./timeline-math";

/** Drag data type carrying an asset id (the library card sets it). */
export const ASSET_DRAG = "application/x-easyvideo-asset";

/** True when a drag carries a library file (types are readable during dragover; data is not). */
export function isAssetDrag(types: readonly string[]): boolean {
  return types.includes(ASSET_DRAG);
}

/**
 * Where a file dropped at `ms` goes on the main track: the nearest clip boundary (start, between
 * two clips, or the end), so a drop never splits a clip by accident.
 */
export function nearestBoundary(placed: readonly PlacedClip[], ms: number): number {
  if (!placed.length) return 0;
  let best = 0;
  for (const b of [0, ...placed.map((p) => p.end)]) if (Math.abs(b - ms) < Math.abs(best - ms)) best = b;
  return best;
}

/** Frame fractions (0..1) of a pointer at (clientX, clientY) over a frame box. */
export function framePoint(
  box: { left: number; top: number; width: number; height: number },
  clientX: number,
  clientY: number,
): { x: number; y: number } {
  const c = (v: number) => Math.round(Math.min(1, Math.max(0, v)) * 1000) / 1000;
  return { x: c((clientX - box.left) / box.width), y: c((clientY - box.top) / box.height) };
}
