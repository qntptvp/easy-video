import { describe, expect, it } from "vitest";

import { ASSET_DRAG, framePoint, isAssetDrag, nearestBoundary } from "./dnd";
import { placeClips } from "./timeline-math";

const placed = placeClips([
  { id: "a", asset_id: "x", in_ms: 0, out_ms: 4000 },
  { id: "b", asset_id: "x", in_ms: 0, out_ms: 6000 },
]);

describe("library drag and drop", () => {
  it("recognises library drags by type", () => {
    expect(isAssetDrag(["text/plain", ASSET_DRAG])).toBe(true);
    expect(isAssetDrag(["text/plain"])).toBe(false); // a clip being reordered
  });

  it("snaps a main-track drop to the nearest clip boundary", () => {
    expect(nearestBoundary(placed, 1500)).toBe(0);
    expect(nearestBoundary(placed, 2500)).toBe(4000);
    expect(nearestBoundary(placed, 8000)).toBe(10000);
    expect(nearestBoundary(placed, 99999)).toBe(10000);
    expect(nearestBoundary([], 5000)).toBe(0);
  });

  it("maps a pointer to frame fractions, clamped to the frame", () => {
    const box = { left: 100, top: 50, width: 400, height: 200 };
    expect(framePoint(box, 300, 150)).toEqual({ x: 0.5, y: 0.5 });
    expect(framePoint(box, 0, 500)).toEqual({ x: 0, y: 1 });
  });
});
