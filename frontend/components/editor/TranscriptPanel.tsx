"use client";

import { useEffect, useMemo, useRef, useState } from "react";

import GlossaryEditor from "./GlossaryEditor";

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
  profileId?: string | null; // the project's channel profile (its glossary)
  lines: TranscriptLine[];
  sources: TranscriptSource[];
  playheadMs: number;
  playing: boolean;
  onSeek: (ms: number) => void;
  /** language: undefined = server default (WHISPER_LANGUAGE), null = auto-detect, "vi"... = forced */
  onTranscribe: (assetId: string, language: string | null | undefined) => void;
  /** Cut the timeline range [startMs, endMs) (an ordinary cut_range). Resolves true on success. */
  onCut: (startMs: number, endMs: number) => Promise<boolean>;
  busy: boolean;
  onError: (msg: string, kind?: "error" | "info") => void;
  /** Make a vertical short from timeline range [startMs, endMs). */
  onShort: (startMs: number, endMs: number) => void;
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
  // word selection (click = select one word + seek, Shift+click = extend), over all lines
  const offsets = useMemo(() => {
    const m = new Map<string, number>();
    let n = 0;
    for (const l of p.lines) {
      m.set(l.key, n);
      n += l.words.length;
    }
    return m;
  }, [p.lines]);
  const flat = useMemo(() => p.lines.flatMap((l) => l.words), [p.lines]);
  const [sel, setSel] = useState<{ a: number; b: number } | null>(null);
  const [selFor, setSelFor] = useState(p.lines);
  if (selFor !== p.lines) {
    // timeline changed (e.g. after a cut): word indexes no longer mean the same words
    setSelFor(p.lines);
    setSel(null);
  }
  const lo = sel ? Math.min(sel.a, sel.b) : -1;
  const hi = sel ? Math.max(sel.a, sel.b) : -1;
  const selStart = sel ? flat[lo]?.start : undefined;
  const selEnd = sel ? flat[hi]?.end : undefined;
  const clickWord = (idx: number, shift: boolean, startMs: number) => {
    if (shift && sel) setSel({ a: sel.a, b: idx });
    else {
      setSel({ a: idx, b: idx });
      p.onSeek(startMs);
    }
  };
  const cutSelection = async () => {
    if (selStart === undefined || selEnd === undefined || selEnd <= selStart) return;
    if (await p.onCut(selStart, selEnd)) setSel(null);
  };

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
      <p className="muted panel-hint">
        Bấm một chữ để nhảy tới đó. Giữ Shift và bấm chữ thứ hai để chọn cả đoạn, rồi cắt bỏ hoặc tạo Short.
      </p>
      <div className="transcript-sources">
        <GlossaryEditor profileId={p.profileId} onSaved={() => undefined} onError={p.onError} />
        {p.sources.map((s) => (
          <SourceStatus key={s.assetId} s={s} onTranscribe={p.onTranscribe} />
        ))}
        {p.sources.length > 1 && (
          <button
            disabled={p.sources.some((s) => s.job?.status === "queued" || s.job?.status === "running")}
            onClick={() => p.sources.forEach((s) => p.onTranscribe(s.assetId, undefined))}
            title="Chép lại mọi video trên timeline (vd. sau khi sửa từ điển)"
          >
            ↻ Chép lại tất cả
          </button>
        )}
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
      {sel && selStart !== undefined && selEnd !== undefined ? (
        <div className="transcript-selbar">
          <span>
            {hi - lo + 1} từ · {formatMs(selEnd - selStart)}
          </span>
          <button className="danger" disabled={p.busy} onClick={() => void cutSelection()} title="Ctrl+Z để hoàn tác">
            ✂ Cắt đoạn này
          </button>
          <button
            disabled={p.busy}
            onClick={() => selStart !== undefined && selEnd !== undefined && p.onShort(selStart, selEnd)}
            title="Tạo project dọc 9:16 mới từ đoạn chữ đã chọn"
          >
            📱 Tạo Short
          </button>
          <button onClick={() => setSel(null)}>Bỏ chọn</button>
        </div>
      ) : (
        p.lines.length > 0 && (
          <div className="muted transcript-hint">Bấm một từ để chọn, Shift+bấm để chọn tới từ khác.</div>
        )
      )}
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
                {l.words.map((w, i) => {
                  const idx = (offsets.get(l.key) ?? 0) + i;
                  const now = l.key === currentKey && w.start <= p.playheadMs && p.playheadMs < w.end;
                  const hit = q && foldText(w.text).includes(q);
                  const picked = idx >= lo && idx <= hi;
                  return (
                    <span
                      key={i}
                      className={`transcript-word ${now ? "now" : ""} ${hit ? "hit" : ""} ${picked ? "sel" : ""}`}
                      onClick={(e) => clickWord(idx, e.shiftKey, w.start)}
                    >
                      {w.text}
                    </span>
                  );
                })}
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
