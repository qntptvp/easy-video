import { describe, expect, it } from "vitest";

import {
  clampLayout,
  DEFAULT_LAYOUT,
  gridTemplates,
  MIN,
  parseLayout,
  RAIL_PX,
  railClick,
  SPLITTER_PX,
} from "./layout";

describe("clampLayout", () => {
  it("keeps the default on a normal screen", () => {
    expect(clampLayout(DEFAULT_LAYOUT, 1920, 1080)).toEqual(DEFAULT_LAYOUT);
  });

  it("applies minimums", () => {
    const l = clampLayout({ ...DEFAULT_LAYOUT, libW: 10, sideW: 10, tlH: 10 }, 1920, 1080);
    expect([l.libW, l.sideW, l.tlH]).toEqual([MIN.libW, MIN.sideW, MIN.tlH]);
  });

  it("never squeezes the preview below its minimum", () => {
    for (const w of [900, 1280, 1920]) {
      const l = clampLayout({ ...DEFAULT_LAYOUT, libW: 900, sideW: 900 }, w, 1080);
      const preview = w - RAIL_PX - l.libW - l.sideW - 2 * SPLITTER_PX;
      expect(preview).toBeGreaterThanOrEqual(MIN.previewW);
      expect(l.libW).toBeGreaterThanOrEqual(MIN.libW);
      expect(l.sideW).toBeGreaterThanOrEqual(MIN.sideW);
    }
    const tall = clampLayout({ ...DEFAULT_LAYOUT, tlH: 5000 }, 1920, 900);
    expect(tall.tlH).toBeLessThan(900 - MIN.previewH);
  });

  it("a closed panel frees its width and keeps its size for later", () => {
    const l = clampLayout({ ...DEFAULT_LAYOUT, sideOpen: false, sideW: 333, libW: 1300 }, 1920, 1080);
    expect(l.sideW).toBe(333);
    expect(1920 - RAIL_PX - l.libW - SPLITTER_PX).toBeGreaterThanOrEqual(MIN.previewW);
  });
});

describe("parseLayout", () => {
  it("falls back to defaults for missing or broken data", () => {
    expect(parseLayout(null)).toEqual(DEFAULT_LAYOUT);
    expect(parseLayout("{oops")).toEqual(DEFAULT_LAYOUT);
    expect(parseLayout('{"libW": "wide", "tlH": 400, "sideOpen": false}')).toEqual({
      ...DEFAULT_LAYOUT,
      tlH: 400,
      sideOpen: false,
    });
    expect(parseLayout('{"leftTab": "captions"}').leftTab).toBe("captions");
    expect(parseLayout('{"leftTab": "bogus"}').leftTab).toBe("library");
  });
});

describe("gridTemplates", () => {
  it("collapses closed panels to zero width", () => {
    expect(gridTemplates(DEFAULT_LAYOUT).columns).toBe("44px 280px 6px minmax(0, 1fr) 6px 300px");
    expect(gridTemplates({ ...DEFAULT_LAYOUT, libOpen: false }).columns).toBe("44px 0px 0px minmax(0, 1fr) 6px 300px");
    expect(gridTemplates(DEFAULT_LAYOUT).rows).toBe("auto minmax(0, 1fr) 6px 260px");
  });
});

describe("railClick", () => {
  it("opens the clicked panel, or closes the left panel when it is already open", () => {
    expect(railClick(DEFAULT_LAYOUT, "captions")).toEqual({ leftTab: "captions", libOpen: true });
    expect(railClick(DEFAULT_LAYOUT, "library")).toEqual({ leftTab: "library", libOpen: false });
    expect(railClick({ ...DEFAULT_LAYOUT, libOpen: false }, "library")).toEqual({ leftTab: "library", libOpen: true });
  });
});
