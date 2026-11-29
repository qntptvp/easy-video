import { describe, expect, it } from "vitest";

import { clock, looksShort, trafficLabel, warnings, type ChannelStats, type VideoStats } from "./stats";

const video = (p: Partial<VideoStats>): VideoStats => ({
  id: "v",
  title: "Cá nướng",
  published_at: null,
  privacy: "public",
  publish_at: null,
  duration_s: 480,
  views: 0,
  likes: 0,
  comments: 0,
  analytics: null,
  ...p,
});

const stats = (videos: VideoStats[]): ChannelStats => ({
  profile_id: "p",
  fetched_at: null,
  analytics_ok: true,
  error: null,
  period_days: 28,
  totals: {},
  days: [],
  traffic: [],
  videos,
});

describe("channel numbers", () => {
  it("formats durations and sources", () => {
    expect(clock(65)).toBe("1:05");
    expect(clock(3725)).toBe("1:02:05");
    expect(trafficLabel("YT_SEARCH")).toBe("Tìm kiếm trên YouTube");
    expect(trafficLabel("NEW_KIND")).toBe("NEW_KIND");
    expect(looksShort({ duration_s: 40 })).toBe(true);
    expect(looksShort({ duration_s: 600 })).toBe(false);
  });

  it("warns about private videos and a weak opening", () => {
    const w = warnings(
      stats([
        video({ privacy: "private" }),
        video({ privacy: "private", publish_at: "2026-12-01T10:00:00Z" }), // scheduled: fine
        video({ title: "Dài", analytics: { views: 40, avg_view_pct: 18 } }),
        video({ title: "Short", duration_s: 30, analytics: { views: 40, avg_view_pct: 18 } }),
      ]),
    );
    expect(w).toHaveLength(2);
    expect(w[0]).toContain("1 video đang Riêng tư");
    expect(w[1]).toContain("“Dài”");
  });
});
