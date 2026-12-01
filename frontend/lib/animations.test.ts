import { describe, expect, it } from "vitest";

import { animState, REACH } from "./animations";

describe("animations", () => {
  const slide = { animation_in: { kind: "slide_up" as const, duration_ms: 400 }, animation_out: null };

  it("slides and fades in, then stays", () => {
    const start = animState(slide, 0, 2000, REACH.text);
    expect(start.alpha).toBe(0);
    expect(start.dy).toBeCloseTo(0.08);
    const half = animState(slide, 200, 2000, REACH.text);
    expect(half.alpha).toBeCloseTo(0.5);
    expect(half.dy).toBeCloseTo(0.04);
    expect(animState(slide, 1000, 2000, REACH.text)).toEqual({ alpha: 1, dx: 0, dy: 0, scale: 1 });
  });

  it("plays the out animation backwards, at most half the time", () => {
    const pop = { animation_in: null, animation_out: { kind: "pop" as const, duration_ms: 3000 } };
    // 1 s element: the 3 s animation is cut to 0.5 s
    expect(animState(pop, 400, 1000, REACH.text).alpha).toBe(1);
    const end = animState(pop, 999, 1000, REACH.text);
    expect(end.alpha).toBeLessThan(0.01);
    expect(end.scale).toBeCloseTo(0.7, 1);
  });
});
