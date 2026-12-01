import { describe, expect, it } from "vitest";

import { placeClips } from "./timeline-math";
import { fittingDuration, maxTransitionMs, transitionStyles } from "./transitions";

const clip = (id: string, a: number, b: number, t?: number) => ({
  id,
  asset_id: "ast_AAAA",
  in_ms: a,
  out_ms: b,
  transition_in: t ? { kind: "dissolve", duration_ms: t } : null,
});

describe("transitions", () => {
  it("overlaps clips like the backend", () => {
    const placed = placeClips([clip("a", 0, 2000), clip("b", 3000, 5000, 500), clip("c", 0, 1000)]);
    expect(placed.map((p) => [p.start, p.end])).toEqual([
      [0, 2000],
      [1500, 3500],
      [3500, 4500],
    ]);
  });

  it("limits the length to half of the shorter clip", () => {
    expect(maxTransitionMs(clip("a", 0, 600), clip("b", 0, 3000))).toBe(300);
    expect(fittingDuration(clip("a", 0, 4000), clip("b", 0, 4000))).toBe(500);
    expect(fittingDuration(clip("a", 0, 150), clip("b", 0, 4000))).toBeNull();
  });

  it("draws a dissolve and a dip", () => {
    expect(transitionStyles("dissolve", 0.25).in.opacity).toBe(0.25);
    const dip = transitionStyles("dip_black", 0.25);
    expect(dip.in.opacity).toBe(0);
    expect(dip.out.filter).toBe("brightness(0.5)");
    expect(transitionStyles("dip_black", 0.75).out.opacity).toBe(0);
  });
});
