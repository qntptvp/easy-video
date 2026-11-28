"use client";

import { useEffect, useRef, useState } from "react";

import { API_URL, api, errorMessage, type Operation, type Schemas, type TimelineState } from "@/lib/api";
import { captionAt, formatMs, type PlacedCaption } from "@/lib/timeline-math";
import ColorField from "@/components/ui/ColorField";

type Caption = Schemas["Caption"];
type Style = Schemas["CaptionStyle"];

/** Ready-made looks (decision 0006 §4: templates with parameters). */
export const CAPTION_PRESETS: { id: string; label: string; style: Partial<Style> }[] = [
  {
    id: "outline",
    label: "Trắng viền đen",
    style: { color: "#FFFFFF", outline_color: "#000000", outline: 3, box: false, highlight: null },
  },
  {
    id: "box",
    label: "Chữ trắng, nền hộp mờ",
    style: { color: "#FFFFFF", outline_color: "#000000", box: true, highlight: null },
  },
  {
    id: "yellow",
    label: "Vàng viền đen",
    style: { color: "#FFE14D", outline_color: "#000000", outline: 3, box: false, highlight: null },
  },
  {
    id: "karaoke",
    label: "Tô sáng từng từ",
    style: { color: "#FFFFFF", outline_color: "#000000", outline: 3, box: false, highlight: "#FFE14D" },
  },
];

const HIGHLIGHT_SWATCHES = ["#FFE14D", "#FF7A00", "#2EC27E", "#1E5EFF", "#D62828"];

/** Same as the backend's CaptionRule defaults. */
const CAPTION_RULE = { max_chars: 42, max_ms: 5000, gap_ms: 600, min_ms: 800 };

type Props = {
  projectId: string;
  state: TimelineState;
  captions: PlacedCaption<Caption>[];
  playheadMs: number;
  playing: boolean;
  busy: boolean;
  selectedId: string | null;
  onSelect: (id: string | null) => void;
  onSeek: (ms: number) => void;
  run: (ops: Operation[]) => Promise<boolean>;
  onState: (st: TimelineState) => void;
  onError: (msg: string, kind?: "error" | "info") => void;
  narration?: Schemas["NarrationOut"] | null; // which captions have a reading (TTS)
  narrating?: boolean; // a narrate job is running
  onNarrate?: (captionIds: string[]) => void; // read these captions aloud; absent = TTS not installed
};

const NARRATION_BADGE: Record<string, { text: string; title: string; className: string } | undefined> = {
  ok: { text: "đã đọc", title: "Câu này đã có lời đọc ở track Lời đọc", className: "nar-ok" },
  stale: { text: "đọc cũ", title: "Chữ đã sửa sau khi đọc: bấm 🔊 để đọc lại", className: "nar-stale" },
  too_long: { text: "dài quá", title: "", className: "nar-long" },
};

export default function CaptionsPanel(p: Props) {
  const cap = p.state.timeline.captions;
  const style = cap?.style ?? {};
  const [plan, setPlan] = useState<{ count: number; replaced: number; version: number } | null>(null);
  const [working, setWorking] = useState(false);
  const [editing, setEditing] = useState<{ id: string; text: string } | null>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const current = captionAt(p.captions, p.playheadMs);
  const narr = new Map((p.narration?.lines ?? []).map((ln) => [ln.caption_id, ln]));

  useEffect(() => {
    if (!p.playing || !current) return;
    listRef.current
      ?.querySelector(`[data-id="${CSS.escape(current.caption.id)}"]`)
      ?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [p.playing, current]);

  async function fromTranscript(dryRun: boolean) {
    setWorking(true);
    try {
      const { data, error } = await api.POST("/api/projects/{project_id}/timeline/captions-from-transcript", {
        params: { path: { project_id: p.projectId } },
        body: { base_version: p.state.version, rule: CAPTION_RULE, dry_run: dryRun },
      });
      if (!data) return p.onError(errorMessage(error));
      if (dryRun) setPlan({ count: data.captions, replaced: data.replaced, version: p.state.version });
      else if (data.state) {
        p.onState(data.state);
        setPlan(null);
        p.onError(`Đã tạo ${data.captions} câu phụ đề — Ctrl+Z để hoàn tác.`, "info");
      }
    } finally {
      setWorking(false);
    }
  }

  const setStyle = (patch: Partial<Style>) => void p.run([{ op: "set_caption_track", style: { ...style, ...patch } }]);
  const preset = CAPTION_PRESETS.find((x) =>
    Object.entries(x.style).every(([k, v]) => (style as Record<string, unknown>)[k] === v),
  );
  const saveEdit = async () => {
    if (!editing) return;
    const old = p.captions.find((c) => c.caption.id === editing.id)?.caption.text;
    const text = editing.text.trim();
    if (!text || text === old) return setEditing(null);
    if (await p.run([{ op: "set_caption", caption_id: editing.id, text }])) setEditing(null);
  };
  const stale = plan !== null && plan.version !== p.state.version;
  const srtUrl = `${API_URL}/api/projects/${p.projectId}/captions.srt?version=${p.state.version}`;

  return (
    <div className="transcript">
      <div className="transcript-source">
        <div className="row" style={{ gap: 4, flexWrap: "wrap" }}>
          <button disabled={working || p.busy} onClick={() => void fromTranscript(true)}>
            Tạo từ lời thoại…
          </button>
          {plan && !stale && (
            <button
              className="primary"
              disabled={working || p.busy || plan.count === 0}
              onClick={() => void fromTranscript(false)}
            >
              {plan.replaced ? `Tạo ${plan.count} câu (thay ${plan.replaced} câu cũ)` : `Tạo ${plan.count} câu`}
            </button>
          )}
          <button
            disabled={p.busy}
            onClick={() =>
              void p.run([
                { op: "add_caption", at_ms: Math.round(p.playheadMs), duration_ms: 2000, text: "Câu mới", words: [] },
              ])
            }
            title="Thêm một câu dài 2 giây tại playhead"
          >
            + Câu tại playhead
          </button>
        </div>
        {plan && !stale && plan.count === 0 && <div className="muted">Chưa có lời thoại nào trên timeline.</div>}
        {stale && <div className="muted">Timeline đã đổi — bấm lại &quot;Tạo từ lời thoại…&quot;.</div>}
      </div>

      <div className="transcript-source caption-style">
        <label className="row">
          Kiểu
          <select
            value={preset?.id ?? ""}
            onChange={(e) => {
              const x = CAPTION_PRESETS.find((c) => c.id === e.target.value);
              if (x) setStyle(x.style);
            }}
            disabled={p.busy}
          >
            {!preset && <option value="">tuỳ chỉnh</option>}
            {CAPTION_PRESETS.map((x) => (
              <option key={x.id} value={x.id}>
                {x.label}
              </option>
            ))}
          </select>
        </label>
        <label className="row">
          Cỡ
          <select
            value={style.size ?? 48}
            onChange={(e) => setStyle({ size: Number(e.target.value) })}
            disabled={p.busy}
          >
            {[32, 40, 48, 56, 64, 80, 96].map((n) => (
              <option key={n} value={n}>
                {n}
              </option>
            ))}
          </select>
          Vị trí
          <select
            value={style.position ?? "bottom"}
            onChange={(e) => setStyle({ position: e.target.value as Style["position"] })}
            disabled={p.busy}
          >
            <option value="bottom">dưới</option>
            <option value="middle">giữa</option>
            <option value="top">trên</option>
          </select>
          <label className="row">
            <input
              type="checkbox"
              checked={!!style.bold}
              onChange={(e) => setStyle({ bold: e.target.checked })}
              disabled={p.busy}
            />
            đậm
          </label>
        </label>
        <label
          className="row"
          title="Từ đang nói đổi màu. Câu đã sửa chữ bằng tay không còn mốc thời gian từng từ nên không tô."
        >
          <input
            type="checkbox"
            checked={!!style.highlight}
            onChange={(e) => setStyle({ highlight: e.target.checked ? HIGHLIGHT_SWATCHES[0] : null })}
            disabled={p.busy}
          />
          tô sáng từ đang nói
        </label>
        {style.highlight && (
          <ColorField
            label="Màu tô"
            value={style.highlight}
            swatches={HIGHLIGHT_SWATCHES}
            onCommit={(hex) => setStyle({ highlight: hex })}
          />
        )}
        <div className="row">
          <label className="row" title="Tắt thì video render không có chữ; file SRT vẫn xuất được">
            <input
              type="checkbox"
              checked={!cap?.muted}
              onChange={(e) => void p.run([{ op: "set_caption_track", muted: !e.target.checked }])}
              disabled={p.busy}
            />
            in chữ vào video khi render
          </label>
          <span style={{ flex: 1 }} />
          <a href={srtUrl} download title="Phụ đề rời cho YouTube, theo đúng phiên bản này">
            Tải SRT
          </a>
        </div>
      </div>

      <div className="muted transcript-hint">{p.captions.length} câu · bấm để nhảy tới · bấm đúp để sửa chữ</div>
      <div className="transcript-lines" ref={listRef}>
        {p.captions.map((c, i) => {
          const id = c.caption.id;
          const now = current?.caption.id === id;
          const canSplit = !!c.caption.words?.length && p.playheadMs > c.start && p.playheadMs < c.end;
          return (
            <div
              key={id}
              data-id={id}
              className={`transcript-line caption-row ${now ? "current" : ""} ${p.selectedId === id ? "selected" : ""}`}
              onClick={() => {
                p.onSelect(id);
                p.onSeek(c.start);
              }}
            >
              <span className="transcript-time mono">{formatMs(c.start).replace(/\.\d+$/, "")}</span>
              {editing?.id === id ? (
                <input
                  autoFocus
                  value={editing.text}
                  onChange={(e) => setEditing({ id, text: e.target.value })}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") void saveEdit();
                    if (e.key === "Escape") setEditing(null);
                  }}
                  onBlur={() => void saveEdit()}
                  onClick={(e) => e.stopPropagation()}
                  style={{ flex: 1 }}
                />
              ) : (
                <span style={{ flex: 1 }} onDoubleClick={() => setEditing({ id, text: c.caption.text })}>
                  {c.caption.text}
                  {(() => {
                    const ln = narr.get(id);
                    const b = ln && NARRATION_BADGE[ln.status];
                    if (!ln || !b) return null;
                    const title =
                      ln.status === "too_long"
                        ? `Lời đọc dài hơn chỗ trống ${formatMs(ln.over_ms)}: rút gọn chữ rồi đọc lại`
                        : b.title;
                    return (
                      <span className={`badge nar ${b.className}`} title={title}>
                        {b.text}
                      </span>
                    );
                  })()}
                </span>
              )}
              <span className="caption-actions" onClick={(e) => e.stopPropagation()}>
                {p.onNarrate && (
                  <button
                    title="Đọc câu này bằng giọng đã chọn (Tự động → Đọc phụ đề)"
                    aria-label="Đọc câu này"
                    disabled={p.busy || p.narrating}
                    onClick={() => p.onNarrate?.([id])}
                  >
                    🔊
                  </button>
                )}
                <button
                  title="Tách câu tại playhead"
                  disabled={p.busy || !canSplit}
                  onClick={() => void p.run([{ op: "split_caption", caption_id: id, at_ms: Math.round(p.playheadMs) }])}
                >
                  ✂
                </button>
                <button
                  title="Gộp với câu sau"
                  disabled={p.busy || i + 1 >= p.captions.length}
                  onClick={() => void p.run([{ op: "merge_captions", caption_id: id }])}
                >
                  ⤓
                </button>
                <button
                  title="Xoá câu"
                  disabled={p.busy}
                  onClick={() => void p.run([{ op: "delete_caption", caption_id: id }])}
                >
                  ×
                </button>
              </span>
            </div>
          );
        })}
        {!p.captions.length && (
          <div className="muted">
            Chưa có phụ đề. Bấm &quot;Tạo từ lời thoại…&quot; (cần chép lời trước, ở panel Sửa theo lời).
          </div>
        )}
      </div>
    </div>
  );
}
