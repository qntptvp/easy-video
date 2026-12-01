import { describe, expect, it } from "vitest";
import { fold, formatLength, kindCounts, uploadState, visibleCards, type ProjectCard } from "./projects";

const card = (over: Partial<ProjectCard>): ProjectCard => ({
  id: "1",
  name: "x",
  head_version: 1,
  profile_id: null,
  created_at: "2026-11-29T00:00:00Z",
  updated_at: "2026-11-29T00:00:00Z",
  kind: "video",
  duration_ms: 0,
  width: 1920,
  height: 1080,
  cover_ms: null,
  ...over,
});

describe("project cards", () => {
  const cards = [
    card({ id: "a", name: "Cá mặt quỷ", kind: "short", updated_at: "2026-12-01T10:00:00Z" }),
    card({ id: "b", name: "Cá Kinmedai", updated_at: "2026-11-30T10:00:00Z", created_at: "2026-12-01T00:00:00Z" }),
    card({ id: "c", name: "Nguồn · trứng", kind: "source" }),
  ];

  it("filters by kind and by name without accents", () => {
    expect(fold("Đồ ĂN")).toBe("do an");
    expect(visibleCards(cards, "all", "ca mat", "updated").map((c) => c.id)).toEqual(["a"]);
    expect(visibleCards(cards, "source", "", "updated").map((c) => c.id)).toEqual(["c"]);
    expect(kindCounts(cards)).toEqual({ all: 3, short: 1, video: 1, source: 1 });
  });

  it("sorts", () => {
    expect(visibleCards(cards, "all", "", "updated").map((c) => c.id)).toEqual(["a", "b", "c"]);
    expect(visibleCards(cards, "all", "", "created")[0].id).toBe("b");
    expect(visibleCards(cards, "all", "", "name").map((c) => c.id)).toEqual(["b", "a", "c"]);
  });

  it("formats lengths", () => {
    expect(formatLength(22_364)).toBe("0:22");
    expect(formatLength(404_200)).toBe("6:44");
    expect(formatLength(3_725_000)).toBe("1:02:05");
  });

  it("says what happened on YouTube", () => {
    const now = new Date("2026-12-01T12:00:00Z");
    expect(uploadState(card({}), now)).toBeNull();
    expect(uploadState(card({ upload_status: "draft" }), now)?.label).toBe("Nháp đăng");
    const later = card({ upload_status: "uploaded", privacy: "private", publish_at: "2026-12-02T11:00:00Z" });
    expect(uploadState(later, now)?.label).toMatch(/^Hẹn /);
    const past = card({ upload_status: "uploaded", privacy: "private", publish_at: "2026-11-30T10:00:00Z" });
    expect(uploadState(past, now)?.label).toBe("Đã đăng");
    expect(uploadState(card({ upload_status: "uploaded", privacy: "public" }), now)?.label).toBe("Đã đăng");
    expect(uploadState(card({ upload_status: "failed" }), now)?.tone).toBe("danger");
  });
});
