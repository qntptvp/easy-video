"use client";

import { useState } from "react";

import FreeElement from "./FreeElement";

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
        x: null, // the template's place; then drag it anywhere
        y: null,
        rotation: 0,
        size: null,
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
        <NumBox
          label="góc"
          value={t.rotation ?? 0}
          onCommit={(v) =>
            void run([{ op: "set_title", title_id: t.id, rotation: Math.max(-180, Math.min(180, v)) } as Operation])
          }
        />
        <NumBox
          label="cỡ"
          value={t.size ?? TEMPLATE_SIZE[t.template]}
          onCommit={(v) =>
            void run([
              { op: "set_title", title_id: t.id, size: Math.max(8, Math.min(600, Math.round(v))) } as Operation,
            ])
          }
        />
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

/** Default font size (at 1080p) of each template, same as the backend's TEMPLATE_PLACE. */
export const TEMPLATE_SIZE: Record<Title["template"], number> = { title: 100, lower_third: 54, label: 38 };

/**
 * Text elements over the preview, looking like the render's ASS templates. Each is a free
 * element (move, resize = font size, rotate). Sizes are relative to the frame height (cqh).
 */
export function TitleOverlay({
  titles,
  playheadMs,
  selectedId,
  onSelect,
  run,
}: {
  titles: PlacedTitle[];
  playheadMs: number;
  selectedId: string | null;
  onSelect: (id: string) => void;
  run: (ops: Operation[]) => Promise<boolean>;
}) {
  const shown = titles.filter((t) => t.start <= playheadMs && playheadMs < t.end);
  return (
    <div className="title-layer">
      {shown.map(({ title }) => {
        const free = title.x != null && title.y != null;
        const size = title.size ?? TEMPLATE_SIZE[title.template];
        const fontSize = `${(size / 1080) * 100}cqh`;
        return (
          <FreeElement
            key={title.id}
            x={free ? title.x! : null}
            y={free ? title.y! : null}
            rotation={title.rotation ?? 0}
            opacity={title.opacity ?? 1}
            className={free ? `title-look ${title.template}` : `title-el ${title.template}`}
            selected={title.id === selectedId}
            onSelect={() => onSelect(title.id)}
            onCommit={(c) =>
              void run([
                {
                  op: "set_title",
                  title_id: title.id,
                  x: c.x,
                  y: c.y,
                  rotation: c.rotation,
                  size: Math.min(600, Math.max(8, Math.round(size * c.factor))),
                } as Operation,
              ])
            }
          >
            <div style={free ? { fontSize } : undefined}>{title.text}</div>
            {title.template === "lower_third" && title.subtitle && (
              <div className="sub" style={free ? { fontSize: `${(size * 0.7 * 100) / 1080}cqh` } : undefined}>
                {title.subtitle}
              </div>
            )}
          </FreeElement>
        );
      })}
    </div>
  );
}

function NumBox({ label, value, onCommit }: { label: string; value: number; onCommit: (v: number) => void }) {
  const [text, setText] = useState(String(value));
  const [seen, setSeen] = useState(value);
  if (seen !== value) {
    setSeen(value);
    setText(String(value));
  }
  const commit = () => {
    const v = parseFloat(text.replace(",", "."));
    if (Number.isFinite(v) && v !== value) onCommit(v);
    else setText(String(value));
  };
  return (
    <label className="row" style={{ gap: 2 }} onClick={(e) => e.stopPropagation()}>
      {label}
      <input
        className="mono"
        value={text}
        onChange={(e) => setText(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
        style={{ width: 40 }}
      />
    </label>
  );
}
