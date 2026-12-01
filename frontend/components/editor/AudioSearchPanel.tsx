"use client";

import { Download, Pause, Play } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import IconButton from "@/components/ui/IconButton";
import { api, errorMessage, type Schemas } from "@/lib/api";
import { formatLength } from "@/lib/projects";

type Hit = Schemas["FreeAudioHit"];
type Provider = "openverse" | "freesound";
type Kind = "music" | "sfx";

/** Left panel "Âm thanh" (E5f): find free music and sound effects (CC0 / CC BY only), listen,
 * fetch into the library. The app keeps each licence and adds CC BY credits on upload. */
export default function AudioSearchPanel({
  onFetched,
  onError,
}: {
  onFetched: () => void;
  onError: (msg: string, kind?: "error" | "info") => void;
}) {
  const [q, setQ] = useState("");
  const [kind, setKind] = useState<Kind>("music");
  const [provider, setProvider] = useState<Provider>("openverse");
  const [hits, setHits] = useState<Hit[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [freesound, setFreesound] = useState(false);
  const [fetching, setFetching] = useState<Record<string, "running" | "done">>({});
  const [playing, setPlaying] = useState<string | null>(null);
  const audio = useRef<HTMLAudioElement | null>(null);

  useEffect(() => {
    void api.GET("/api/free-audio/status").then(({ data }) => data && setFreesound(data.freesound));
    return () => audio.current?.pause();
  }, []);

  async function search(e?: React.FormEvent) {
    e?.preventDefault();
    if (!q.trim()) return;
    setBusy(true);
    setNote(null);
    const { data, error } = await api.GET("/api/free-audio/search", {
      params: { query: { q: q.trim(), kind, provider } },
    });
    setBusy(false);
    if (!data) return setNote(errorMessage(error));
    setHits(data);
    if (!data.length) setNote('Không có bài nào (CC0 / CC BY) khớp. Thử từ tiếng Anh, ví dụ "calm piano".');
  }

  function listen(h: Hit) {
    const key = `${h.provider}:${h.id}`;
    if (playing === key) {
      audio.current?.pause();
      return setPlaying(null);
    }
    audio.current?.pause();
    if (!h.preview_url) return;
    const a = new Audio(h.preview_url);
    a.onended = () => setPlaying(null);
    a.play().catch(() => setPlaying(null));
    audio.current = a;
    setPlaying(key);
  }

  async function fetchHit(h: Hit) {
    const key = `${h.provider}:${h.id}`;
    setFetching((f) => ({ ...f, [key]: "running" }));
    const { data, error } = await api.POST("/api/free-audio/fetch", {
      body: { provider: h.provider as Provider, id: h.id },
    });
    if (!data) {
      setFetching((f) => {
        const next = { ...f };
        delete next[key];
        return next;
      });
      return onError(errorMessage(error));
    }
    for (let i = 0; i < 90; i++) {
      await new Promise((r) => setTimeout(r, 1000));
      const { data: j } = await api.GET("/api/jobs/{job_id}", { params: { path: { job_id: data.id } } });
      if (j?.status === "succeeded") {
        setFetching((f) => ({ ...f, [key]: "done" }));
        onFetched();
        return onError(`Đã tải "${h.title}" vào thư viện.`, "info");
      }
      if (j?.status === "failed") {
        setFetching((f) => {
          const next = { ...f };
          delete next[key];
          return next;
        });
        return onError(`Không tải được: ${j.error ?? ""}`);
      }
    }
  }

  return (
    <div className="aud-panel">
      <form className="aud-search" onSubmit={(e) => void search(e)}>
        <div className="segmented" role="group" aria-label="Loại âm thanh">
          <button type="button" aria-pressed={kind === "music"} onClick={() => setKind("music")}>
            Nhạc
          </button>
          <button type="button" aria-pressed={kind === "sfx"} onClick={() => setKind("sfx")}>
            Tiếng động
          </button>
        </div>
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder={kind === "music" ? "calm cooking piano…" : "sizzle, knife chop…"}
          aria-label="Từ khoá (tiếng Anh cho nhiều kết quả)"
        />
        <div className="row">
          <select value={provider} onChange={(e) => setProvider(e.target.value as Provider)} aria-label="Kho">
            <option value="openverse">Openverse</option>
            <option value="freesound" disabled={!freesound}>
              Freesound{freesound ? "" : " (cần khoá API)"}
            </option>
          </select>
          <button className="primary" disabled={busy || !q.trim()}>
            {busy ? "Đang tìm…" : "Tìm"}
          </button>
        </div>
      </form>
      <p className="muted aud-hint">
        Chỉ hiện bài CC0 và CC BY (được dùng khi kiếm tiền, được cắt ghép). Bài CC BY: app tự ghi nguồn vào mô tả
        YouTube khi đăng. Thư viện âm thanh của YouTube không có API: tải trong Studio rồi kéo vào đây.
      </p>
      {note && <p className="muted">{note}</p>}
      <ul className="aud-list">
        {(hits ?? []).map((h) => {
          const key = `${h.provider}:${h.id}`;
          const state = fetching[key];
          return (
            <li key={key} className="aud-item">
              <IconButton
                icon={playing === key ? <Pause size={14} /> : <Play size={14} />}
                label={playing === key ? "Dừng nghe thử" : "Nghe thử"}
                disabled={!h.preview_url}
                onClick={() => listen(h)}
              />
              <div className="aud-info">
                <a href={h.page_url} target="_blank" rel="noreferrer" className="aud-title" title={h.title}>
                  {h.title}
                </a>
                <span className="muted aud-meta">
                  {h.creator && `${h.creator} · `}
                  {h.duration_ms ? `${formatLength(h.duration_ms)} · ` : ""}
                  <span className={`aud-lic ${h.license}`}>
                    {h.license === "by" ? `CC BY ${h.license_version}` : "CC0"}
                  </span>
                </span>
              </div>
              <IconButton
                icon={<Download size={14} />}
                label={state === "done" ? "Đã tải vào thư viện" : state ? "Đang tải…" : "Tải vào thư viện"}
                disabled={!!state}
                onClick={() => void fetchHit(h)}
              />
            </li>
          );
        })}
      </ul>
    </div>
  );
}
