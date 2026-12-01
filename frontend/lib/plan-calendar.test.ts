import { describe, expect, it } from "vitest";

import { byDay, dayKey, hourLabel, weekDays, type PlanItem } from "./plan";

const at = (y: number, m: number, d: number, h: number) => new Date(y, m - 1, d, h, 0).toISOString();

describe("plan calendar", () => {
  it("lists the 7 days from Monday and marks today", () => {
    const days = weekDays("2026-11-30", new Date(2026, 11, 2, 9));
    expect(days.map((d) => d.day)).toEqual(["T2", "T3", "T4", "T5", "T6", "T7", "CN"]);
    expect(days[0]).toMatchObject({ key: "2026-11-30", date: "30/11", today: false });
    expect(days.find((d) => d.today)?.key).toBe("2026-12-02");
  });

  it("puts items on their local day, in time order; no time → unscheduled", () => {
    const items = [
      { id: "late", publish_at: at(2026, 12, 2, 18) },
      { id: "early", publish_at: at(2026, 12, 2, 10) },
      { id: "fri", publish_at: at(2026, 12, 4, 18) },
      { id: "none", publish_at: null },
    ] as PlanItem[];
    const { days, unscheduled } = byDay(items);
    expect(days.get("2026-12-02")?.map((i) => i.id)).toEqual(["early", "late"]);
    expect(days.get(dayKey(at(2026, 12, 4, 18)))?.map((i) => i.id)).toEqual(["fri"]);
    expect(unscheduled.map((i) => i.id)).toEqual(["none"]);
    expect(hourLabel(at(2026, 12, 4, 18))).toBe("18:00");
  });
});
