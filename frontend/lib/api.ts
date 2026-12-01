import createClient from "openapi-fetch";

import type { components, paths } from "./api-types";

/** Types generated from the backend's OpenAPI schema (pnpm gen:api). Never hand-written. */
export type Schemas = components["schemas"];
export type Timeline = Schemas["Timeline"];
export type Clip = Schemas["Clip"];
export type TimelineState = Schemas["TimelineStateOut"];
export type Asset = Schemas["AssetOut"];
export type Job = Schemas["JobOut"];
export type Project = Schemas["ProjectOut"];
export type Operation = Schemas["OperationBatch"]["ops"][number];

export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000").replace(/\/$/, "");

export const api = createClient<paths>({ baseUrl: API_URL });

export const proxyUrl = (assetId: string) => `${API_URL}/api/assets/${assetId}/proxy`;
export const posterUrl = (assetId: string) => `${API_URL}/api/assets/${assetId}/poster`;
/** A JPEG of the main track at timeline time t_ms (head version). */
export const timelineFrameUrl = (projectId: string, tMs: number, width = 480) =>
  `${API_URL}/api/projects/${projectId}/timeline/frame?t_ms=${tMs}&width=${width}`;
export const thumbSheetUrl = (assetId: string) => `${API_URL}/api/assets/${assetId}/thumbnails`;
export const renderOutputUrl = (jobId: string) => `${API_URL}/api/jobs/${jobId}/output`;
export const jobEventsUrl = () => `${API_URL}/api/jobs/events`;
export const voiceSampleUrl = (voiceId: string) => `${API_URL}/api/voices/${voiceId}/sample`;
export const timelineEventsUrl = (projectId: string) => `${API_URL}/api/projects/${projectId}/timeline/events`;

export type ApiErrorDetail = { code?: string; message?: string; head_version?: number };

/** Extract a readable message from a FastAPI error body. */
export function errorMessage(error: unknown): string {
  if (!error || typeof error !== "object") return String(error);
  const detail = (error as { detail?: unknown }).detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((d: { loc?: unknown[]; msg?: string }) => `${(d.loc ?? []).slice(1).join(".")}: ${d.msg}`)
      .join("; ");
  }
  if (detail && typeof detail === "object") {
    const d = detail as ApiErrorDetail;
    return d.code ? `${d.code}: ${d.message ?? ""}` : (d.message ?? JSON.stringify(d));
  }
  return JSON.stringify(error);
}

/** Upload a file as the raw request body, reporting progress (0..1). */
export function uploadAsset(file: File, onProgress: (p: number) => void): Promise<Asset> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${API_URL}/api/assets?filename=${encodeURIComponent(file.name)}`);
    xhr.setRequestHeader("Content-Type", "application/octet-stream");
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) onProgress(e.loaded / e.total);
    };
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) resolve(JSON.parse(xhr.responseText) as Asset);
      else reject(new Error(`upload failed (${xhr.status}): ${xhr.responseText}`));
    };
    xhr.onerror = () => reject(new Error("upload failed: network error"));
    xhr.send(file);
  });
}
