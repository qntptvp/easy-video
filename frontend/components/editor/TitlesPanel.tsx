"use client";

import { useState } from "react";

import type { Operation, Schemas } from "@/lib/api";
import { formatMs } from "@/lib/timeline-math";

type Title = Schemas["Title"];
export type PlacedTitle = { title: Title; start: number; end: number };

export const TEMPLATES: { id: Title["template"]; label: string; hint: string }[] = [
  { id: "title", label: "Tiêu đề", hint: "Chữ to giữa màn hình, hiện dần rồi tắt dần" },
  { id: "lower_third", label: "Lower-third", hint: "Tên + mô tả ở góc dưới trái, trên nền mờ" },
  { id: "label", label: "Nhãn góc", hint: "Chữ nhỏ góc trên trái, trên nền mờ" },
];

type Props = {
  titles: PlacedTitle[];
  playheadMs: number;
  busy: boolean;
  selectedId: string | null;
  onSelect: (id: string | null) => void;
  onSeek: (ms: number) => void;
  run: (ops: Operation[]) => Promise<boolean>;
};

/** Text elements: add from a template at the playhead, edit, delete. */
export default function TitlesPanel(p: Props) {
  const add = (template: Title["template"]) =>
    void p.run([
      {
        op: "add_title",
        at_ms: Math.round(p.playheadMs),
        duration_ms: 3000,
        template,
        text: template === "lower_third" ? "Tên" : template === "label" ? "Nhãn" : "Tiêu đề",
        subtitle: template === "lower_third" ? "Mô tả" : null,
      },
    ]);
  return (
    <div className="transcript">
      <div className="transcript-source">
        <div className="muted" style={{ fontSize: 12 }}>
          Thêm tại playhead (dài 3 giây; gắn vào clip nên đi theo khi cắt):
        </div>
        <div className="row" style={{ flexWrap: "wrap", gap: 4 }}>
          {TEMPLATES.map((t) => (
            <button key={t.id} disabled={p.busy} title={t.hint} onClick={() => add(t.id)}>
              + {t.label}
            </button>
          ))}
        </div>
      </div>
      <div className="transcript-lines">
        {p.titles.map((pt) => (
          <TitleRow
            key={`${pt.title.id}:${pt.title.text}:${pt.title.subtitle ?? ""}:${pt.title.duration_ms}:${pt.title.template}`}
            pt={pt}
            selected={pt.title.id === p.selectedId}
            busy={p.busy}
            onSelect={() => {
              p.onSelect(pt.title.id);
              p.onSeek(pt.start);
            }}
            run={p.run}
          />
        ))}
        {!p.titles.length && <div className="muted">Chưa có chữ nào.</div>}
      </div>
    </div>
  );
}

function TitleRow({
  pt,
  selected,
  busy,
  onSelect,
  run,
}: {
  pt: PlacedTitle;
  selected: boolean;
  busy: boolean;
  onSelect: () => void;
  run: Props["run"];
}) {
  const t = pt.title;
  const [text, setText] = useState(t.text);
  const [sub, setSub] = useState(t.subtitle ?? "");
  const [dur, setDur] = useState(String(t.duration_ms / 1000));
  const commit = () => {
    const ms = Math.round(parseFloat(dur.replace(",", ".")) * 1000);
    const patch: Record<string, unknown> = {};
    if (text.trim() && text.trim() !== t.text) patch.text = text.trim();
    if (t.template === "lower_third" && sub.trim() !== (t.subtitle ?? "")) patch.subtitle = sub.trim();
    if (Number.isFinite(ms) && ms > 0 && ms !== t.duration_ms) patch.duration_ms = ms;
    if (Object.keys(patch).length) void run([{ op: "set_title", title_id: t.id, ...patch } as Operation]);
  };
  const onKey = (e: React.KeyboardEvent<HTMLInputElement>) => e.key === "Enter" && e.currentTarget.blur();
  return (
    <div className={`title-row${selected ? " selected" : ""}`} onClick={onSelect}>
      <div className="row" style={{ gap: 4 }}>
        <span className="transcript-time mono">{formatMs(pt.start).replace(/\.\d+$/, "")}</span>
        <select
          value={t.template}
          disabled={busy}
          onClick={(e) => e.stopPropagation()}
          onChange={(e) =>
            void run([{ op: "set_title", title_id: t.id, template: e.target.value as Title["template"] } as Operation])
          }
        >
          {TEMPLATES.map((x) => (
            <option key={x.id} value={x.id}>
              {x.label}
            </option>
          ))}
        </select>
        <input
          className="mono"
          value={dur}
          onChange={(e) => setDur(e.target.value)}
          onBlur={commit}
          onKeyDown={onKey}
          onClick={(e) => e.stopPropagation()}
          style={{ width: 44 }}
          title="Thời lượng (giây)"
        />
        s
        <span style={{ flex: 1 }} />
        <button
          className="danger"
          disabled={busy}
          title="Xoá"
          onClick={(e) => {
            e.stopPropagation();
            void run([{ op: "delete_title", title_id: t.id }]);
          }}
        >
          ×
        </button>
      </div>
      <input
        value={text}
        onChange={(e) => setText(e.target.value)}
        onBlur={commit}
        onKeyDown={onKey}
        onClick={(e) => e.stopPropagation()}
        style={{ width: "100%" }}
      />
      {t.template === "lower_third" && (
        <input
          value={sub}
          placeholder="dòng mô tả"
          onChange={(e) => setSub(e.target.value)}
          onBlur={commit}
          onKeyDown={onKey}
          onClick={(e) => e.stopPropagation()}
          style={{ width: "100%" }}
        />
      )}
    </div>
  );
}

/** Text elements over the preview, styled like the render's ASS templates (sizes for 1080p). */
export function TitleOverlay({ titles, playheadMs }: { titles: PlacedTitle[]; playheadMs: number }) {
  const shown = titles.filter((t) => t.start <= playheadMs && playheadMs < t.end);
  return (
    <div className="title-layer">
      {shown.map(({ title }) => (
        <div key={title.id} className={`title-el ${title.template}`}>
          <div>{title.text}</div>
          {title.template === "lower_third" && title.subtitle && <div className="sub">{title.subtitle}</div>}
        </div>
      ))}
    </div>
  );
}
