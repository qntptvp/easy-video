import { describe, expect, it } from "vitest";

import { normalizeNum, parseNum, scrubNum, stepNum } from "./field-math";

describe("number field", () => {
  it("parses typed numbers, including comma decimals and the Unicode minus", () => {
    expect([parseNum("1,5"), parseNum(" -6 "), parseNum("−12"), parseNum("+3"), parseNum(".5")]).toEqual([
      1.5, -6, -12, 3, 0.5,
    ]);
    expect([parseNum(""), parseNum("abc"), parseNum("1.2.3"), parseNum("5dB")]).toEqual([null, null, null, null]);
  });

  it("clamps and rounds", () => {
    expect(normalizeNum(250, { min: 0, max: 100 })).toBe(100);
    expect(normalizeNum(-5, { min: 0 })).toBe(0);
    expect(normalizeNum(0.123456, { decimals: 3 })).toBe(0.123);
  });

  it("scrubs one step per 4 px, ten with Shift, within limits", () => {
    expect(scrubNum(10, 12, { step: 1 }, false)).toBe(13);
    expect(scrubNum(10, -8, { step: 0.5 }, false)).toBe(9);
    expect(scrubNum(10, 4, { step: 1 }, true)).toBe(20);
    expect(scrubNum(10, 3, { step: 1 }, false)).toBe(10); // under one step
    expect(scrubNum(0, -400, { step: 1, min: -60 }, false)).toBe(-60);
  });

  it("steps with arrow keys", () => {
    expect(stepNum(0, 1, { step: 0.1, decimals: 2 }, false)).toBe(0.1);
    expect(stepNum(5, -1, { step: 1, min: 0 }, true)).toBe(0);
  });
});
