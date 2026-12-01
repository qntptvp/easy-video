import { describe, expect, it } from "vitest";

import { COLOR_PRESETS, colorPresetOf, cssFilter, ZOOM_PRESETS, zoomPresetOf, zoomTransform } from "./effects";

describe("clip effects", () => {
  it("knows which preset the values came from", () => {
    const bw = COLOR_PRESETS.find((p) => p.key === "bw")!;
    expect(colorPresetOf({ color: bw.color, blur: 0, vignette: 0 })).toBe("bw");
    expect(colorPresetOf({ color: { ...bw.color, brightness: 0.2 }, blur: 0, vignette: 0 })).toBe("custom");
    expect(colorPresetOf(null)).toBeNull();
    expect(zoomPresetOf({ zoom: ZOOM_PRESETS[0].zoom, blur: 0, vignette: 0 })).toBe("in");
  });

  it("draws colour with CSS filters", () => {
    expect(cssFilter(null, 360)).toBe("");
    expect(cssFilter({ color: { brightness: 0, contrast: 1, saturation: 0, warmth: 0 } }, 360)).toBe("saturate(0)");
    expect(cssFilter({ blur: 0.5 }, 360)).toBe("blur(2px)");
  });

  it("zooms from the first to the last frame, inside the picture", () => {
    const zin = { zoom: ZOOM_PRESETS[0].zoom, blur: 0, vignette: 0 };
    expect(zoomTransform(zin, 0)).toBe("scale(1) translate(0%, 0%)");
    expect(zoomTransform(zin, 1)).toBe("scale(1.2) translate(0%, 0%)");
    const edge = {
      zoom: { from_scale: 1.25, to_scale: 1.25, from_x: 0, from_y: 0.5, to_x: 0, to_y: 0.5 },
      blur: 0,
      vignette: 0,
    };
    expect(zoomTransform(edge, 0)).toBe("scale(1.25) translate(10%, 0%)"); // clamped to the left edge
  });
});
