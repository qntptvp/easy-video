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
  timelineTranscript,
  lineAt,
  foldText,
  splitWords,
  placeCaptions,
  captionAt,
  trimItemEdge,
  trimSpanEdge,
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

describe("timelineTranscript", () => {
  const w = (start_ms: number, end_ms: number, text: string) => ({ start_ms, end_ms, text });
  // asset A: two sentences; the first straddles the cut between clip a (A 0..4000) and clip c (A 6000..)
  const A = [
    {
      start_ms: 3000,
      end_ms: 6800,
      text: "một hai ba bốn",
      words: [w(3000, 3500, " một"), w(3500, 3900, " hai"), w(4000, 5900, " ba"), w(6000, 6800, " bốn")],
    },
    { start_ms: 7000, end_ms: 8000, text: "năm", words: [] },
    { start_ms: 12000, end_ms: 13000, text: "ngoài clip", words: [w(12000, 13000, " ngoài")] },
  ];
  const segs = (id: string) => (id === "ast_A" ? A : undefined);

  it("keeps only words still on the timeline, in timeline time", () => {
    const lines = timelineTranscript(placeClips(clips), segs);
    // clip a at 0: "một hai" ; clip b (asset B): nothing ; clip c at 6000 (A from 6000): "bốn", "năm"
    expect(lines.map((l) => l.words.map((x) => x.text.trim()).join(" "))).toEqual(["một hai", "bốn", "năm"]);
    expect(lines[0]).toMatchObject({ clipId: "clp_a", start: 3000, end: 3900, cutBefore: false });
    expect(lines[1]).toMatchObject({ clipId: "clp_c", start: 6000, end: 6800, cutBefore: true });
    expect(lines[2]).toMatchObject({ start: 7000, end: 8000, cutBefore: false }); // no word timings → one word
  });

  it("a split (contiguous source) is not a cut", () => {
    const split = [
      { id: "clp_1", asset_id: "ast_A", in_ms: 0, out_ms: 3700 },
      { id: "clp_2", asset_id: "ast_A", in_ms: 3700, out_ms: 9000 },
    ];
    const lines = timelineTranscript(placeClips(split), segs);
    expect(lines.map((l) => [l.clipId, l.words.length, l.cutBefore])).toEqual([
      ["clp_1", 1, false], // " một" (midpoint 3250); " hai" midpoint 3700 belongs to clip 2
      ["clp_2", 3, false],
      ["clp_2", 1, false],
    ]);
    expect(lines[1].start).toBe(3700); // " hai" starts at 3500 in source but clip 2 starts at 3700
  });

  it("finds the current line", () => {
    const lines = timelineTranscript(placeClips(clips), segs);
    expect(lineAt(lines, 0)).toBe(-1);
    expect(lineAt(lines, 3200)).toBe(0);
    expect(lineAt(lines, 5000)).toBe(0); // between lines: the last one started
    expect(lineAt(lines, 7500)).toBe(2);
    expect(lineAt([], 100)).toBe(-1);
  });

  it("folds Vietnamese text for search", () => {
    expect(foldText("Chào các bạn, ĐƯỜNG đi")).toBe("chao cac ban, duong di");
  });
});

describe("splitWords", () => {
  const w = (start: number, end: number, text: string) => ({ start, end, text });
  it("breaks at pauses, sentence ends and length", () => {
    const words = [w(0, 300, " Xin"), w(300, 600, " chào."), w(600, 900, " Hôm"), w(2000, 2300, " nay")];
    expect(splitWords(words).map((l) => l.map((x) => x.text.trim()).join(" "))).toEqual(["Xin chào.", "Hôm", "nay"]);
    const long = Array.from({ length: 40 }, (_, i) => w(i * 400, i * 400 + 390, " chữ"));
    const lines = splitWords(long);
    expect(lines.length).toBeGreaterThan(1);
    expect(lines.every((l) => l[l.length - 1].end - l[0].start <= 12_000)).toBe(true);
    expect(lines.flat()).toHaveLength(40);
  });
  it("keeps a single short line", () => {
    expect(splitWords([w(0, 100, " a"), w(100, 200, " b")])).toHaveLength(1);
    expect(splitWords([])).toEqual([]);
  });
});

describe("captions", () => {
  const cap = (id: string, clip_id: string, offset_ms: number, duration_ms: number) => ({
    id,
    anchor: { clip_id, offset_ms },
    duration_ms,
    text: id,
  });
  it("places captions through their anchor and finds the current one", () => {
    // clp_a 0..4000, clp_b 4000..6000, clp_c 6000..9000
    const pc = placeCaptions(
      [cap("cap_late", "clp_c", 2500, 2000), cap("cap_b", "clp_b", 500, 1000), cap("cap_x", "clp_gone", 0, 10)],
      placeClips(clips),
    );
    expect(pc.map((c) => [c.caption.id, c.start, c.end])).toEqual([
      ["cap_b", 4500, 5500],
      ["cap_late", 8500, 9000], // cut at the end of the timeline
    ]);
    expect(captionAt(pc, 4499)).toBeUndefined();
    expect(captionAt(pc, 4500)?.caption.id).toBe("cap_b");
    expect(captionAt(pc, 5500)).toBeUndefined();
    expect(captionAt(pc, 8999)?.caption.id).toBe("cap_late");
  });
});

describe("trimming items", () => {
  const item = { in_ms: 2000, out_ms: 6000 }; // 4 s of source, placed at 10 s
  it("end edge changes where it stops, within the source", () => {
    expect(trimItemEdge(item, 10_000, "end", -1000, 20_000, 40, false)).toEqual({
      start: 10_000,
      in_ms: 2000,
      out_ms: 5000,
    });
    expect(trimItemEdge(item, 10_000, "end", 99_000, 20_000, 40, false).out_ms).toBe(20_000);
    expect(trimItemEdge(item, 10_000, "end", -99_000, 20_000, 40, false).out_ms).toBe(2040); // min length
  });
  it("start edge keeps the end in place and slides the in-point", () => {
    expect(trimItemEdge(item, 10_000, "start", 1500, 20_000, 40, false)).toEqual({
      start: 11_500,
      in_ms: 3500,
      out_ms: 6000,
    });
    // extending left is limited by the source start (in 0) ...
    expect(trimItemEdge(item, 10_000, "start", -5000, 20_000, 40, false)).toEqual({
      start: 8000,
      in_ms: 0,
      out_ms: 6000,
    });
    // ... and by the timeline start
    expect(trimItemEdge(item, 500, "start", -5000, 20_000, 40, false)).toEqual({ start: 0, in_ms: 1500, out_ms: 6000 });
    expect(trimItemEdge(item, 10_000, "start", 99_000, 20_000, 40, false).in_ms).toBe(5960);
  });
  it("a still just gets shorter or longer", () => {
    const still = { in_ms: 0, out_ms: 5000 };
    expect(trimItemEdge(still, 3000, "start", -2000, 3_600_000, 40, true)).toEqual({
      start: 1000,
      in_ms: 0,
      out_ms: 7000,
    });
    expect(trimItemEdge(still, 3000, "start", 1000, 3_600_000, 40, true)).toEqual({
      start: 4000,
      in_ms: 0,
      out_ms: 4000,
    });
  });
  it("spans (titles, captions)", () => {
    expect(trimSpanEdge(1000, 3000, "end", 500, 40)).toEqual({ start: 1000, duration: 3500 });
    expect(trimSpanEdge(1000, 3000, "start", -2000, 40)).toEqual({ start: 0, duration: 4000 });
    expect(trimSpanEdge(1000, 3000, "start", 9000, 40)).toEqual({ start: 3960, duration: 40 });
  });
});
