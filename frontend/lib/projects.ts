/** The Project page (U5a): filters, sort and the YouTube state of a card. */
import type { Schemas } from "@/lib/api";

export type ProjectCard = Schemas["ProjectCardOut"];
export type CardKind = ProjectCard["kind"];
export type KindFilter = "all" | CardKind;
export type CardSort = "updated" | "created" | "name";

export const KIND_LABEL: Record<CardKind, string> = { short: "Short", video: "Video dài", source: "Nguồn" };
export const FILTERS: readonly { value: KindFilter; label: string }[] = [
  { value: "all", label: "Tất cả" },
  { value: "short", label: "Short" },
  { value: "video", label: "Video dài" },
  { value: "source", label: "Nguồn" },
];
export const SORTS: readonly { value: CardSort; label: string }[] = [
  { value: "updated", label: "Sửa gần nhất" },
  { value: "created", label: "Mới tạo" },
  { value: "name", label: "Tên" },
];

/** Lower case, no accents: "Cá mặt quỷ" matches "ca mat quy". */
export function fold(s: string): string {
  return s.normalize("NFD").replace(/\p{M}/gu, "").replace(/đ/g, "d").replace(/Đ/g, "d").toLowerCase();
}

export function visibleCards(
  cards: readonly ProjectCard[],
  kind: KindFilter,
  query: string,
  sort: CardSort,
): ProjectCard[] {
  const q = fold(query.trim());
  const out = cards.filter((c) => (kind === "all" || c.kind === kind) && (!q || fold(c.name).includes(q)));
  const by: Record<CardSort, (a: ProjectCard, b: ProjectCard) => number> = {
    updated: (a, b) => b.updated_at.localeCompare(a.updated_at),
    created: (a, b) => b.created_at.localeCompare(a.created_at),
    name: (a, b) => a.name.localeCompare(b.name, "vi"),
  };
  return out.sort(by[sort]);
}

export function kindCounts(cards: readonly ProjectCard[]): Record<KindFilter, number> {
  const n: Record<KindFilter, number> = { all: cards.length, short: 0, video: 0, source: 0 };
  for (const c of cards) n[c.kind] += 1;
  return n;
}

/** "0:22", "6:44", "1:02:05". */
export function formatLength(ms: number): string {
  const s = Math.round(ms / 1000);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const ss = String(s % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${ss}` : `${m}:${ss}`;
}

export type UploadTone = "ok" | "warn" | "danger" | "muted";

/** What the card says about YouTube, or null when nothing was prepared yet. */
export function uploadState(c: ProjectCard, now: Date = new Date()): { label: string; tone: UploadTone } | null {
  switch (c.upload_status) {
    case null:
    case undefined:
      return null;
    case "draft":
      return { label: "Nháp đăng", tone: "muted" };
    case "queued":
    case "uploading":
      return { label: "Đang tải lên…", tone: "warn" };
    case "failed":
      return { label: "Lỗi tải lên", tone: "danger" };
    case "uploaded": {
      const at = c.publish_at ? new Date(c.publish_at) : null;
      if (c.privacy === "private" && at && at > now) {
        const day = at.toLocaleString("vi-VN", { weekday: "short", day: "numeric", month: "numeric" });
        return { label: `Hẹn ${day}`, tone: "warn" };
      }
      // privacy may have changed in Studio since: say what the app did, not what YouTube shows
      if (c.privacy === "private" && !at) return { label: "Đã tải lên", tone: "ok" };
      return { label: "Đã đăng", tone: "ok" };
    }
    default:
      return { label: c.upload_status, tone: "muted" };
  }
}
