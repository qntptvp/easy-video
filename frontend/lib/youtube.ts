import { API_URL, type Schemas } from "./api";

export type Upload = Schemas["UploadOut"];
export type UploadDraft = Schemas["UploadDraft"];
export type YouTubeStatus = Schemas["YouTubeStatusOut"];

export const PRIVACY_VI: Record<UploadDraft["privacy"], string> = {
  private: "Riêng tư",
  unlisted: "Không công khai (ai có link mới xem)",
  public: "Công khai",
};

export const UPLOAD_STATUS_VI: Record<Upload["status"], string> = {
  draft: "bản nháp",
  queued: "đang chờ tải lên",
  uploading: "đang tải lên",
  uploaded: "đã tải lên",
  failed: "lỗi",
};

export const MAX_UNVERIFIED_MS = 15 * 60 * 1000; // channels without phone verification

export const videoUrl = (id: string) => `https://youtu.be/${id}`;
export const studioUrl = (id: string) => `https://studio.youtube.com/video/${id}/edit`;

/** POSTs that send something to YouTube or Google: only from the app's own page (header). */
export async function youtubePost(path: string, body?: unknown, raw?: BodyInit): Promise<Response> {
  return fetch(`${API_URL}${path}`, {
    method: "POST",
    headers: {
      "X-EasyVideo": "youtube",
      ...(raw === undefined ? { "Content-Type": "application/json" } : {}),
    },
    body: raw ?? (body === undefined ? undefined : JSON.stringify(body)),
  });
}

export async function errorText(r: Response): Promise<string> {
  try {
    const j = (await r.json()) as { detail?: unknown };
    if (typeof j.detail === "string") return j.detail;
    if (Array.isArray(j.detail)) return j.detail.map((d: { msg?: string }) => d.msg).join("; ");
    return JSON.stringify(j.detail);
  } catch {
    return `${r.status}`;
  }
}

/** "a, b ,c" → ["a","b","c"] (YouTube tags). */
export function parseTags(s: string): string[] {
  return s
    .split(",")
    .map((t) => t.trim())
    .filter(Boolean);
}

/** datetime-local value (local time) ↔ ISO in UTC. */
export function toLocalInput(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function fromLocalInput(v: string): string | null {
  return v ? new Date(v).toISOString() : null;
}
