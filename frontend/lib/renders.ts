import type { Schemas } from "./api";

export type RendersUsage = Schemas["RendersOut"];

/** 1536 → "1,5 KB", 365_000_000 → "348 MB" (binary units, Vietnamese decimal comma). */
export function formatBytes(n: number): string {
  const units = ["B", "KB", "MB", "GB", "TB"];
  let v = n;
  let i = 0;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i += 1;
  }
  const text = i === 0 || v >= 100 ? String(Math.round(v)) : v.toFixed(1).replace(".", ",");
  return `${text} ${units[i]}`;
}

/** What "Dọn bản render" would delete: renders already on YouTube plus leftover files. */
export function cleanable(u: RendersUsage): { files: number; bytes: number } {
  return { files: u.uploaded.files + u.orphan.files, bytes: u.uploaded.bytes + u.orphan.bytes };
}
