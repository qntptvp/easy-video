"use client";

import { useEffect, useState } from "react";

import { API_URL, type Schemas } from "@/lib/api";

type ThumbnailText = Schemas["ThumbnailText"];

export const LOOKS: { value: ThumbnailText["look"]; label: string }[] = [
  { value: "yellow", label: "Chữ vàng viền đen" },
  { value: "outline", label: "Chữ trắng viền đen" },
  { value: "white_box", label: "Chữ đen trên nền trắng" },
  { value: "red_banner", label: "Chữ trắng trên băng đỏ" },
];
export const PLACES: { value: ThumbnailText["position"]; label: string }[] = [
  { value: "left", label: "Bên trái" },
  { value: "right", label: "Bên phải" },
  { value: "center", label: "Giữa" },
  { value: "bottom", label: "Dưới" },
];

/** E5e: the thumbnail of a draft, a frame of the video plus big words, previewed as YouTube
 * will get it. Nothing is sent from here: the draft keeps `thumbnail_ms` and `thumbnail_text`. */
export default function ThumbnailDesigner({
  projectId,
  version,
  atMs,
  text,
  onChange,
}: {
  projectId: string;
  version: number;
  atMs: number | null | undefined;
  text: ThumbnailText | null | undefined;
  onChange: (patch: { thumbnail_ms?: number | null; thumbnail_text?: ThumbnailText | null }) => void;
}) {
  const [img, setImg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const key = JSON.stringify([projectId, version, atMs, text]);

  useEffect(() => {
    if (atMs == null) return;
    let url: string | null = null;
    const ctl = new AbortController();
    // a short pause so typing does not render a picture per key
    const t = window.setTimeout(async () => {
      try {
        const r = await fetch(`${API_URL}/api/projects/${projectId}/thumbnail-preview`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ version, at_ms: atMs, text: text ?? null }),
          signal: ctl.signal,
        });
        if (!r.ok) throw new Error(((await r.json()) as { detail?: string }).detail ?? r.statusText);
        url = URL.createObjectURL(await r.blob());
        setImg(url);
        setErr(null);
      } catch (e) {
        if (!ctl.signal.aborted) setErr(`Chưa xem trước được: ${String((e as Error).message ?? e)}`);
      }
    }, 350);
    return () => {
      window.clearTimeout(t);
      ctl.abort();
      if (url) URL.revokeObjectURL(url);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `key` holds every input
  }, [key]);

  const set = (patch: Partial<ThumbnailText>) => {
    const next = { look: "yellow" as const, position: "left" as const, text: "", ...(text ?? {}), ...patch };
    onChange({ thumbnail_text: next.text.trim() ? { ...next, subtitle: next.subtitle || null } : null });
  };

  return (
    <fieldset className="thumb-designer">
      <legend>Ảnh thu nhỏ</legend>
      <label className="row">
        Khung hình tại giây
        <input
          type="number"
          min={0}
          step={0.1}
          style={{ width: 80 }}
          value={atMs == null ? "" : atMs / 1000}
          onChange={(e) =>
            onChange({ thumbnail_ms: e.target.value === "" ? null : Math.round(Number(e.target.value) * 1000) })
          }
          placeholder="tự động"
        />
        <span className="muted">(để trống: YouTube tự chọn khung hình, không có chữ)</span>
      </label>
      {atMs != null && (
        <div className="thumb-grid">
          <div className="thumb-fields">
            <label className="field">
              <span className="field-label">Chữ to</span>
              <input
                value={text?.text ?? ""}
                maxLength={40}
                placeholder="3–4 chữ, đừng lặp lại tiêu đề"
                onChange={(e) => set({ text: e.target.value })}
              />
            </label>
            <label className="field">
              <span className="field-label">Dòng nhỏ</span>
              <input
                value={text?.subtitle ?? ""}
                maxLength={60}
                placeholder="tuỳ chọn"
                disabled={!text?.text}
                onChange={(e) => set({ subtitle: e.target.value })}
              />
            </label>
            <label className="field">
              <span className="field-label">Kiểu</span>
              <select
                value={text?.look ?? "yellow"}
                disabled={!text?.text}
                onChange={(e) => set({ look: e.target.value as ThumbnailText["look"] })}
              >
                {LOOKS.map((l) => (
                  <option key={l.value} value={l.value}>
                    {l.label}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              <span className="field-label">Vị trí</span>
              <select
                value={text?.position ?? "left"}
                disabled={!text?.text}
                onChange={(e) => set({ position: e.target.value as ThumbnailText["position"] })}
              >
                {PLACES.map((l) => (
                  <option key={l.value} value={l.value}>
                    {l.label}
                  </option>
                ))}
              </select>
            </label>
            <p className="muted">
              Ảnh lấy từ file gốc (nét hơn, không dính phụ đề), cỡ 1280×720. Ảnh riêng cần kênh đã xác minh số điện
              thoại (youtube.com/verify).
            </p>
          </div>
          <div className="thumb-preview">
            {/* eslint-disable-next-line @next/next/no-img-element -- a blob from the local API */}
            {img && <img src={img} alt="Ảnh thu nhỏ sẽ gửi lên YouTube" />}
            {!img && !err && <span className="muted">Đang dựng ảnh…</span>}
            {err && <span className="error">{err}</span>}
          </div>
        </div>
      )}
    </fieldset>
  );
}
