import type { Schemas } from "./api";

export type ChannelStats = Schemas["ChannelStatsOut"];
export type VideoStats = Schemas["VideoStatsOut"];

/** YouTube Analytics traffic source types (insightTrafficSourceType) in plain Vietnamese. */
const TRAFFIC_VI: Record<string, string> = {
  YT_SEARCH: "Tìm kiếm trên YouTube",
  RELATED_VIDEO: "Video đề xuất",
  SUBSCRIBER: "Trang chủ, người đăng ký",
  SHORTS: "Trình xem Shorts",
  YT_CHANNEL: "Trang kênh",
  PLAYLIST: "Danh sách phát",
  EXT_URL: "Trang ngoài YouTube",
  NO_LINK_OTHER: "Trực tiếp hoặc không rõ",
  NO_LINK_EMBEDDED: "Video nhúng",
  NOTIFICATION: "Thông báo",
  END_SCREEN: "Màn hình kết thúc",
  HASHTAGS: "Hashtag",
  YT_OTHER_PAGE: "Trang khác của YouTube",
  ADVERTISING: "Quảng cáo",
};

export const trafficLabel = (source: string) => TRAFFIC_VI[source] ?? source;

/** 65 → "1:05", 3725 → "1:02:05". */
export function clock(seconds: number): string {
  const s = Math.max(0, Math.round(seconds));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const ss = String(s % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${ss}` : `${m}:${ss}`;
}

/** YouTube treats vertical videos up to 3 minutes as Shorts; the API does not say which is
 * which, so this is a guess by length only. */
export const looksShort = (v: Pick<VideoStats, "duration_s">) => v.duration_s > 0 && v.duration_s <= 180;

/** What the owner should fix first, in plain words (chiến lược §0, §6). */
export function warnings(st: ChannelStats): string[] {
  const out: string[] = [];
  const hidden = st.videos.filter((v) => v.privacy === "private" && !v.publish_at);
  if (hidden.length)
    out.push(
      `${hidden.length} video đang Riêng tư (chỉ bạn xem được): ${hidden
        .slice(0, 3)
        .map((v) => `“${v.title}”`)
        .join(", ")}${hidden.length > 3 ? "…" : ""}. Đổi sang Công khai trong Studio nếu muốn có người xem.`,
    );
  for (const v of st.videos) {
    const a = v.analytics as { views?: number; avg_view_pct?: number } | null;
    if (a && (a.views ?? 0) >= 20 && (a.avg_view_pct ?? 100) < 30 && !looksShort(v))
      out.push(`“${v.title}”: người xem chỉ xem trung bình ${a.avg_view_pct}% video: xem lại phần mở đầu.`);
  }
  return out;
}
