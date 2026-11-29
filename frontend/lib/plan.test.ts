import { describe, expect, it } from "vitest";

import { clockMs, parseClock, publishable, shiftWeek, weekLabel, type PlanItem } from "./plan";

describe("content plan helpers", () => {
  it("reads and writes times", () => {
    expect(parseClock("1:05")).toBe(65_000);
    expect(parseClock("65")).toBe(65_000);
    expect(parseClock("1:02:03")).toBe(3_723_000);
    expect(parseClock("abc")).toBeNull();
    expect(clockMs(65_400)).toBe("1:05");
  });

  it("moves between weeks", () => {
    expect(shiftWeek("2026-11-30", 1)).toBe("2026-12-07");
    expect(shiftWeek("2026-11-30", -1)).toBe("2026-11-23");
    expect(weekLabel("2026-11-30")).toBe("30/11 – 6/12");
  });

  it("only publishes built, watched, complete drafts", () => {
    const base = { status: "built", reviewed: true, upload_problems: [] } as unknown as PlanItem;
    const items = [
      { ...base, id: "a" },
      { ...base, id: "b", reviewed: false },
      { ...base, id: "c", upload_problems: ["cần tiêu đề"] },
      { ...base, id: "d", status: "rendering" },
    ] as PlanItem[];
    expect(publishable(items).map((i) => i.id)).toEqual(["a"]);
  });
});
