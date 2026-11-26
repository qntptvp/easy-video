import { describe, expect, it } from "vitest";

import {
  assetColor,
  clipAt,
  formatMs,
  frameMs,
  placeClips,
  placeWithOverride,
  sourceTimeAt,
  totalDuration,
  trimRange,
  silentOffsets,
  cutOffsets,
} from "./timeline-math";

const clips = [
  { id: "clp_a", asset_id: "ast_A", in_ms: 0, out_ms: 4000 },
  { id: "clp_b", asset_id: "ast_B", in_ms: 1000, out_ms: 3000 },
  { id: "clp_c", asset_id: "ast_A", in_ms: 6000, out_ms: 9000 },
];

describe("placeClips", () => {
  it("derives positions from order", () => {
    const p = placeClips(clips);
    expect(p.map((x) => [x.start, x.end])).toEqual([
      [0, 4000],
      [4000, 6000],
      [6000, 9000],
    ]);
    expect(totalDuration(p)).toBe(9000);
  });

  it("handles an empty track", () => {
    expect(totalDuration(placeClips([]))).toBe(0);
  });
});

describe("clipAt / sourceTimeAt", () => {
  const p = placeClips(clips);
  it("maps a boundary to the next clip", () => {
    expect(clipAt(p, 4000)?.clip.id).toBe("clp_b");
  });
  it("maps timeline time to source time", () => {
    expect(sourceTimeAt(p, 4500)).toBe(1500);
    expect(sourceTimeAt(p, 6000)).toBe(6000);
  });
  it("returns undefined past the end", () => {
    expect(clipAt(p, 9000)).toBeUndefined();
    expect(sourceTimeAt(p, 9000)).toBeUndefined();
  });
});

describe("formatting", () => {
  it("formats ms", () => {
    expect(formatMs(83_456)).toBe("01:23.456");
    expect(formatMs(3_723_004)).toBe("1:02:03.004");
    expect(formatMs(0)).toBe("00:00.000");
  });
  it("computes frame duration", () => {
    expect(frameMs({ num: 30, den: 1 })).toBeCloseTo(33.333, 2);
    expect(frameMs({ num: 30000, den: 1001 })).toBeCloseTo(33.367, 2);
  });
  it("gives stable colours", () => {
    expect(assetColor("ast_A")).toBe(assetColor("ast_A"));
  });
});

describe("trimRange", () => {
  const clip = { id: "clp_a", asset_id: "ast_A", in_ms: 1000, out_ms: 4000 };
  it("moves the in point", () => {
    expect(trimRange(clip, "in", 500, 10_000, 34)).toEqual({ in_ms: 1500, out_ms: 4000 });
    expect(trimRange(clip, "in", -5000, 10_000, 34)).toEqual({ in_ms: 0, out_ms: 4000 });
  });
  it("keeps at least one frame", () => {
    expect(trimRange(clip, "in", 9999, 10_000, 34)).toEqual({ in_ms: 3966, out_ms: 4000 });
    expect(trimRange(clip, "out", -9999, 10_000, 34)).toEqual({ in_ms: 1000, out_ms: 1034 });
  });
  it("stops at the end of the asset", () => {
    expect(trimRange(clip, "out", 99_999, 10_000, 34)).toEqual({ in_ms: 1000, out_ms: 10_000 });
  });
});

describe("placeWithOverride", () => {
  it("ripples later clips", () => {
    const p = placeWithOverride(clips, "clp_a", { in_ms: 0, out_ms: 1000 });
    expect(p.map((x) => [x.start, x.end])).toEqual([
      [0, 1000],
      [1000, 3000],
      [3000, 6000],
    ]);
  });
});

describe("silentOffsets / cutOffsets", () => {
  const clip = { id: "clp_a", asset_id: "ast_A", in_ms: 1000, out_ms: 9000 };
  it("returns silence inside the clip as offsets", () => {
    const speech: [number, number][] = [
      [0, 2000],
      [3000, 5000],
      [8000, 12000],
    ];
    expect(silentOffsets(clip, speech)).toEqual([
      [1000, 2000],
      [4000, 7000],
    ]);
  });
  it("treats a clip without speech as fully silent", () => {
    expect(silentOffsets(clip, [])).toEqual([[0, 8000]]);
  });
  it("keeps only cuts strictly inside", () => {
    expect(cutOffsets(clip, [1000, 2500, 9000])).toEqual([1500]);
  });
});
