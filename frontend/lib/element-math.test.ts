import { describe, expect, it } from "vitest";

import { dragMove, dragRotation, dragScale, dragWidth, normAngle } from "./element-math";

const C = { x: 100, y: 100 };

describe("element geometry", () => {
  it("rotation follows the knob, clockwise, with optional snapping", () => {
    // knob straight above the centre, dragged to the right of it: +90 (clockwise on screen)
    expect(dragRotation(C, { x: 100, y: 50 }, { x: 150, y: 100 }, 0, false)).toBe(90);
    expect(dragRotation(C, { x: 100, y: 50 }, { x: 50, y: 100 }, 0, false)).toBe(-90);
    expect(dragRotation(C, { x: 100, y: 50 }, { x: 150, y: 100 }, 120, false)).toBe(-150); // wraps
    const near = dragRotation(C, { x: 100, y: 50 }, { x: 113, y: 52 }, 0, false);
    expect(near).toBeGreaterThan(10);
    expect(dragRotation(C, { x: 100, y: 50 }, { x: 113, y: 52 }, 0, true)).toBe(15);
  });

  it("normalises angles", () => {
    expect([normAngle(190), normAngle(-190), normAngle(360), normAngle(180)]).toEqual([-170, 170, 0, 180]);
  });

  it("size factor is the ratio of distances to the centre, whatever the direction", () => {
    expect(dragScale(C, { x: 150, y: 150 }, { x: 200, y: 200 })).toBeCloseTo(2);
    expect(dragScale(C, { x: 150, y: 100 }, { x: 100, y: 125 })).toBeCloseTo(0.5); // rotated handle
    expect(dragScale(C, { x: 100, y: 100 }, { x: 300, y: 300 })).toBe(1); // degenerate start
    expect(dragScale(C, { x: 150, y: 150 }, { x: 100, y: 100 })).toBe(0.05);
  });

  it("moves in frame fractions within the limits", () => {
    expect(dragMove({ x: 0.5, y: 0.5 }, 64, -36, 640, 360)).toEqual({ x: 0.6, y: 0.4 });
    expect(dragMove({ x: 0.5, y: 0.5 }, 5000, 5000, 640, 360)).toEqual({ x: 1.5, y: 1.5 });
  });

  it("box width follows the side handle along the element's own axis", () => {
    // C = (100, 100); right handle at 150 dragged to 125: half the width
    expect(dragWidth(C, { x: 150, y: 100 }, { x: 125, y: 100 }, 0, 0.6)).toBeCloseTo(0.3);
    expect(dragWidth(C, { x: 50, y: 100 }, { x: 0, y: 100 }, 0, 0.4)).toBeCloseTo(0.8); // left handle
    // rotated 90°: the box's x axis points down, so moving sideways changes nothing
    expect(dragWidth(C, { x: 100, y: 150 }, { x: 180, y: 175 }, 90, 0.5)).toBeCloseTo(0.75);
    expect(dragWidth(C, { x: 150, y: 100 }, { x: 900, y: 100 }, 0, 0.5)).toBe(1); // at most the frame
    expect(dragWidth(C, { x: 150, y: 100 }, { x: 100, y: 100 }, 0, 0.5)).toBe(0.05);
  });
});
