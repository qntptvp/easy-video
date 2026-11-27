"use client";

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
            key={pt.title.id}
            pt={pt}
            selected={pt.title.id === p.selectedId}
            onSelect={() => {
              p.onSelect(pt.title.id);
              p.onSeek(pt.start);
            }}
          />
        ))}
        {!p.titles.length && <div className="muted">Chưa có chữ nào.</div>}
      </div>
    </div>
  );
}

/** One text element in the list: click to select it (its properties open on the right). */
function TitleRow({ pt, selected, onSelect }: { pt: PlacedTitle; selected: boolean; onSelect: () => void }) {
  const t = pt.title;
  return (
    <button type="button" className={`title-row${selected ? " selected" : ""}`} onClick={onSelect}>
      <span className="row" style={{ gap: 6 }}>
        <span className="transcript-time mono">{formatMs(pt.start).replace(/\.\d+$/, "")}</span>
        <span className="muted">{TEMPLATES.find((x) => x.id === t.template)?.label}</span>
      </span>
      <span className="title-row-text">{t.text}</span>
    </button>
  );
}

/** Default font size (at 1080p) of each template, same as the backend's TEMPLATE_PLACE. */
export const TEMPLATE_SIZE: Record<Title["template"], number> = { title: 100, lower_third: 54, label: 38 };

/** Default centre (frame fractions) of each template, same as the backend's TEMPLATE_PLACE. */
export const TEMPLATE_POS: Record<Title["template"], [number, number]> = {
  title: [0.5, 0.5],
  lower_third: [0.25, 0.8],
  label: [0.12, 0.07],
};

/**
 * Text elements over the preview, looking like the render's ASS templates. Each is a free
 * element (move, resize = font size, rotate). Sizes are relative to the frame height (cqh).
 */
export function TitleOverlay({
  titles,
  playheadMs,
  selectedId,
  onSelect,
  onContext,
  run,
}: {
  titles: PlacedTitle[];
  playheadMs: number;
  selectedId: string | null;
  onSelect: (id: string) => void;
  onContext?: (id: string, x: number, y: number) => void;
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
            onContextMenu={(e) => onContext?.(title.id, e.clientX, e.clientY)}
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
