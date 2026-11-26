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
  itemStart,
  dbToGain,
  duckGain,
  duckIntervals,
  fadeGain,
  timelineSpeech,
  filmstripTiles,
  fitZoom,
  sliderToZoom,
  zoomToSlider,
  ZOOM_MAX,
  ZOOM_MIN,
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

describe("zoom", () => {
  it("maps slider ends to the zoom limits and back", () => {
    expect(sliderToZoom(0)).toBeCloseTo(ZOOM_MIN);
    expect(sliderToZoom(1000)).toBeCloseTo(ZOOM_MAX);
    expect(zoomToSlider(sliderToZoom(437))).toBeCloseTo(437);
  });
  it("clamps", () => {
    expect(zoomToSlider(10_000)).toBeCloseTo(1000);
    expect(sliderToZoom(-5)).toBeCloseTo(ZOOM_MIN);
  });
  it("fits a 1 h timeline into 1440 px", () => {
    expect(fitZoom(3_600_000, 1440)).toBeCloseTo(0.389, 2);
    expect(fitZoom(0, 1000)).toBe(60);
  });
});

describe("filmstripTiles", () => {
  const sheet = { interval_ms: 1000, count: 20, cols: 10, rows: 2, tile_width: 128, tile_height: 72 };
  it("picks the frame nearest each tile centre", () => {
    // 10 s clip from source 5 s, 60 px/s → 600 px; tiles 48 px tall → 85.3 px wide → 8 tiles
    const tiles = filmstripTiles({ id: "c", asset_id: "a", in_ms: 5000, out_ms: 15000 }, 0.06, sheet, 48);
    expect(tiles.length).toBe(8);
    expect(tiles[0].k).toBe(6); // centre at 5 s + 0.71 s
    expect(tiles.map((t) => t.k)).toEqual([...tiles.map((t) => t.k)].sort((a, b) => a - b));
    expect(tiles[tiles.length - 1].k).toBeLessThanOrEqual(19);
  });
  it("caps the tile count", () => {
    expect(filmstripTiles({ id: "c", asset_id: "a", in_ms: 0, out_ms: 20000 }, 10, sheet, 48, 50).length).toBe(50);
  });
});

describe("audio math", () => {
  it("converts dB", () => {
    expect(dbToGain(0)).toBe(1);
    expect(dbToGain(-20)).toBeCloseTo(0.1);
  });
  it("maps speech to the timeline", () => {
    const p = placeClips(clips);
    const speech = timelineSpeech(p, (id) => (id === "ast_A" ? [[3000, 7000]] : undefined));
    // clip a = A[0..4000] at 0, clip c = A[6000..9000] at 6000
    expect(speech).toEqual([
      [3000, 4000],
      [6000, 7000],
    ]);
  });
  it("matches the backend duck envelope", () => {
    const held = duckIntervals(
      [
        [2000, 2500],
        [2700, 3000],
        [8000, 9000],
      ],
      300,
    );
    expect(held).toEqual([
      [2000, 3000],
      [8000, 9000],
    ]);
    expect(duckGain(1000, held, -20, 300)).toBeCloseTo(1);
    expect(duckGain(2500, held, -20, 300)).toBeCloseTo(0.1);
    expect(duckGain(1850, held, -20, 300)).toBeCloseTo(0.55);
  });
  it("fades", () => {
    expect(fadeGain(250, 4000, 1000, 2000)).toBeCloseTo(0.25);
    expect(fadeGain(3000, 4000, 1000, 2000)).toBeCloseTo(0.5);
    expect(fadeGain(2000, 4000, 0, 0)).toBe(1);
  });
});

describe("itemStart", () => {
  const p = placeClips(clips);
  it("resolves anchors through the clip position", () => {
    expect(itemStart({ anchor: { clip_id: "clp_b", offset_ms: 500 } }, p)).toBe(4500);
    expect(itemStart({ start_ms: 1234 }, p)).toBe(1234);
  });
});
