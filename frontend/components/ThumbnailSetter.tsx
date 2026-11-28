"use client";

import { useState } from "react";

import { errorText, youtubePost, type Upload } from "@/lib/youtube";

/** Set (again) the thumbnail of an uploaded video from a frame of its render. YouTube allows
 * custom thumbnails only on phone-verified channels (youtube.com/verify). */
export default function ThumbnailSetter({ upload, onDone }: { upload: Upload; onDone: (u: Upload) => void }) {
  const [sec, setSec] = useState(upload.draft.thumbnail_ms != null ? String(upload.draft.thumbnail_ms / 1000) : "1");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);

  async function set() {
    setBusy(true);
    try {
      const r = await youtubePost(`/api/youtube/uploads/${upload.id}/thumbnail`, {
        at_ms: Math.max(0, Math.round(Number(sec) * 1000)),
      });
      if (!r.ok) return setMsg(await errorText(r));
      setMsg("Đã đặt ảnh thu nhỏ.");
      onDone((await r.json()) as Upload);
    } finally {
      setBusy(false);
    }
  }

  return (
    <span className="row thumb-setter">
      Ảnh thu nhỏ: khung tại giây
      <input
        type="number"
        min={0}
        step={0.1}
        value={sec}
        onChange={(e) => setSec(e.target.value)}
        style={{ width: 70 }}
        aria-label="Giây của khung hình làm ảnh thu nhỏ"
      />
      <button disabled={busy || sec === ""} onClick={() => void set()}>
        {busy ? "Đang đặt…" : "Đặt ảnh thu nhỏ"}
      </button>
      {msg && <span className="muted">{msg}</span>}
    </span>
  );
}
