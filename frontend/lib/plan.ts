import type { Schemas } from "./api";

export type PlanWeek = Schemas["PlanWeekOut"];
export type PlanItem = Schemas["PlanItemOut"];

export const PLAN_STATUS_VI: Record<PlanItem["status"], string> = {
  proposed: "đề xuất",
  approved: "đã duyệt",
  rejected: "đã bỏ",
  building: "đang dựng…",
  rendering: "đang render…",
  built: "đã dựng, chờ bạn xem",
  published: "đã gửi lên YouTube",
  failed: "lỗi",
};

/** "1:05" or "65" → 65000 ms; null when not a time. */
export function parseClock(text: string): number | null {
  const t = text.trim();
  if (!/^\d+(:\d{1,2}){0,2}(\.\d+)?$/.test(t)) return null;
  const parts = t.split(":").map(Number);
  const s = parts.reduce((acc, p) => acc * 60 + p, 0);
  return Math.round(s * 1000);
}

/** 65000 → "1:05". */
export function clockMs(ms: number | null | undefined): string {
  if (ms == null) return "";
  const s = Math.round(ms / 1000);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

/** Monday (YYYY-MM-DD) + n weeks. */
export function shiftWeek(weekStart: string, n: number): string {
  const d = new Date(`${weekStart}T12:00:00`);
  d.setDate(d.getDate() + 7 * n);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

export function weekLabel(weekStart: string): string {
  const a = new Date(`${weekStart}T12:00:00`);
  const b = new Date(a);
  b.setDate(b.getDate() + 6);
  const f = (d: Date) => `${d.getDate()}/${d.getMonth() + 1}`;
  return `${f(a)} – ${f(b)}`;
}

/** "Thứ Hai 18:00, 30/11" in local time. */
export function slotLabel(iso: string): string {
  const d = new Date(iso);
  const days = ["Chủ nhật", "Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy"];
  return `${days[d.getDay()]} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}, ${d.getDate()}/${d.getMonth() + 1}`;
}

/** Lines the owner can publish in one go (built and marked as watched, draft complete). */
export const publishable = (items: PlanItem[]) =>
  items.filter((i) => i.status === "built" && i.reviewed && !(i.upload_problems ?? []).length);

/** Local calendar day "YYYY-MM-DD" of an instant. */
export function dayKey(iso: string): string {
  const d = new Date(iso);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

const SHORT_DAYS = ["CN", "T2", "T3", "T4", "T5", "T6", "T7"];

/** The 7 days of a week (Monday first) for the calendar: key, "T2", "30/11", today? */
export function weekDays(
  weekStart: string,
  now: Date = new Date(),
): { key: string; day: string; date: string; today: boolean }[] {
  const today = dayKey(now.toISOString());
  return Array.from({ length: 7 }, (_, n) => {
    const d = new Date(`${weekStart}T12:00:00`);
    d.setDate(d.getDate() + n);
    const key = dayKey(d.toISOString());
    return { key, day: SHORT_DAYS[d.getDay()], date: `${d.getDate()}/${d.getMonth() + 1}`, today: key === today };
  });
}

/** "18:00" in local time. */
export function hourLabel(iso: string): string {
  const d = new Date(iso);
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

/** Items of the calendar by day; the ones without a time go to "unscheduled". */
export function byDay(items: PlanItem[]): { days: Map<string, PlanItem[]>; unscheduled: PlanItem[] } {
  const days = new Map<string, PlanItem[]>();
  const unscheduled: PlanItem[] = [];
  for (const i of items) {
    if (!i.publish_at) {
      unscheduled.push(i);
      continue;
    }
    const k = dayKey(i.publish_at);
    days.set(k, [...(days.get(k) ?? []), i]);
  }
  for (const list of days.values()) list.sort((a, b) => (a.publish_at ?? "").localeCompare(b.publish_at ?? ""));
  return { days, unscheduled };
}
