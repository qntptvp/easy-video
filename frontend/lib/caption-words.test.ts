import { describe, expect, it } from "vitest";

import { spokenWords } from "./caption-words";

const W = (offset_ms: number, duration_ms: number, text: string) => ({ offset_ms, duration_ms, text });
const HELLO = [W(0, 400, " Xin"), W(500, 400, " chào")];

describe("spokenWords", () => {
  it("marks the word being spoken, none in the gap between words", () => {
    expect(spokenWords("Xin chào", HELLO, 600)).toEqual([
      { text: "Xin", on: false },
      { text: "chào", on: true },
    ]);
    expect(spokenWords("Xin chào", HELLO, 450)?.some((w) => w.on)).toBe(false);
  });
  it("gives up when the text no longer matches its words", () => {
    expect(spokenWords("Chào cả nhà", HELLO, 0)).toBeNull();
    expect(spokenWords("Xin chào", [], 0)).toBeNull();
    expect(spokenWords("Xin chào", undefined, 0)).toBeNull();
  });
});
