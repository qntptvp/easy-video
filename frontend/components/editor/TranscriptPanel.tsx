"use client";

import { useEffect, useMemo, useRef, useState } from "react";

import type { Job } from "@/lib/api";
import { foldText, formatMs, lineAt, type TranscriptLine } from "@/lib/timeline-math";

/** Transcript state of one asset used in the timeline. */
export type TranscriptSource = {
  assetId: string;
  name: string;
  language: string | null | undefined; // undefined = no transcript yet
  model?: string;
  job?: Job; // latest transcribe job
};

type Props = {
  lines: TranscriptLine[];
  sources: TranscriptSource[];
  playheadMs: number;
  playing: boolean;
  onSeek: (ms: number) => void;
  /** language: undefined = server default (WHISPER_LANGUAGE), null = auto-detect, "vi"... = forced */
  onTranscribe: (assetId: string, language: string | null | undefined) => void;
};

const LANGS: [string, string][] = [
  ["", "mặc định"],
  ["auto", "tự nhận"],
  ["vi", "Tiếng Việt"],
  ["en", "English"],
];

export default function TranscriptPanel(p: Props) {
  const [query, setQuery] = useState("");
  const listRef = useRef<HTMLDivElement>(null);
  const q = foldText(query.trim());
  const matches = useMemo(
    () => (q ? p.lines.filter((l) => foldText(l.words.map((w) => w.text).join("")).includes(q)) : p.lines),
    [p.lines, q],
  );
  const current = lineAt(p.lines, p.playheadMs);
  const currentKey = current >= 0 ? p.lines[current].key : null;

  // keep the spoken line in view while playing (not while the user scrolls a paused list)
  useEffect(() => {
    if (!p.playing || !currentKey) return;
    listRef.current
      ?.querySelector(`[data-key="${CSS.escape(currentKey)}"]`)
      ?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [p.playing, currentKey]);

  return (
    <div className="transcript">
      <div className="transcript-sources">
        {p.sources.map((s) => (
          <SourceStatus key={s.assetId} s={s} onTranscribe={p.onTranscribe} />
        ))}
        {!p.sources.length && <div className="muted">Timeline chưa có clip nào có tiếng.</div>}
      </div>
      <input
        type="search"
        placeholder="Tìm trong lời thoại (không cần dấu)…"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        aria-label="Tìm trong lời thoại"
      />
      {q && <div className="muted">{matches.length} dòng khớp</div>}
      <div className="transcript-lines" ref={listRef}>
        {matches.map((l) => (
          <div key={l.key} data-key={l.key}>
            {l.cutBefore && !q && (
              <div className="transcript-cut" title="Có đoạn bị cắt bỏ ở đây">
                ✂
              </div>
            )}
            <div className={`transcript-line ${l.key === currentKey ? "current" : ""}`}>
              <button className="transcript-time mono" onClick={() => p.onSeek(l.start)} title="Nhảy tới câu này">
                {formatMs(l.start).replace(/\.\d+$/, "")}
              </button>
              <span>
                {l.words.map((w, i) => (
                  <span
                    key={i}
                    className={`transcript-word ${
                      l.key === currentKey && w.start <= p.playheadMs && p.playheadMs < w.end ? "now" : ""
                    } ${q && foldText(w.text).includes(q) ? "hit" : ""}`}
                    onClick={() => p.onSeek(w.start)}
                  >
                    {w.text}
                  </span>
                ))}
              </span>
            </div>
          </div>
        ))}
        {!p.lines.length && p.sources.some((s) => s.language !== undefined) && (
          <div className="muted">Không có lời nói nào còn trên timeline.</div>
        )}
      </div>
    </div>
  );
}

function SourceStatus({ s, onTranscribe }: { s: TranscriptSource; onTranscribe: Props["onTranscribe"] }) {
  const [lang, setLang] = useState("");
  const job = s.job;
  const busy = job?.status === "queued" || job?.status === "running";
  let text: string;
  if (job?.status === "queued") text = "chờ worker gpu…";
  else if (job?.status === "running") text = `${job.message ?? "đang chép lời"} ${Math.round(job.progress * 100)}%`;
  else if (job?.status === "failed") text = `chép lời lỗi: ${job.error?.slice(-160) ?? ""}`;
  else if (s.language === undefined) text = "chưa có lời thoại";
  else if (s.language === null) text = "không có lời nói";
  else text = `đã chép lời · ${s.language}${s.model ? ` · ${s.model}` : ""}`;
  const run = () => onTranscribe(s.assetId, lang === "" ? undefined : lang === "auto" ? null : lang);
  return (
    <div className="transcript-source">
      <div className="row" style={{ gap: 4 }}>
        <span className="transcript-name" title={s.name}>
          {s.name}
        </span>
        <select value={lang} onChange={(e) => setLang(e.target.value)} disabled={busy} aria-label="Ngôn ngữ">
          {LANGS.map(([v, label]) => (
            <option key={v} value={v}>
              {label}
            </option>
          ))}
        </select>
        <button disabled={busy} onClick={run} title="Chép lời (faster-whisper, hàng đợi gpu)">
          {s.language === undefined ? "Chép lời" : "↻"}
        </button>
      </div>
      <div className={job?.status === "failed" ? "error" : "muted"} style={{ fontSize: 12 }}>
        {text}
      </div>
      {busy && (
        <div className="progress">
          <div style={{ width: `${(job?.progress ?? 0) * 100}%` }} />
        </div>
      )}
    </div>
  );
}
