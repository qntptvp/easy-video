"use client";

import { animState, isAnimated, REACH } from "@/lib/animations";

import { useEffect, useState } from "react";

import FreeElement from "./FreeElement";

import { api, type Operation, type Schemas } from "@/lib/api";
import { formatMs } from "@/lib/timeline-math";
import { assFontScale, titleCss } from "@/lib/title-style";

type Title = Schemas["Title"];
type Preset = Schemas["TitlePreset"];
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

/** Text elements: templates (backend presets) shown as previews; click adds one at the playhead. */
export default function TitlesPanel(p: Props) {
  const [presets, setPresets] = useState<Preset[] | null>(null);
  useEffect(() => {
    void api.GET("/api/title-presets").then(({ data }) => setPresets(data ?? []));
  }, []);
  const add = (pr: Preset) =>
    void p.run([
      {
        op: "add_title",
        at_ms: Math.round(p.playheadMs),
        duration_ms: 3000,
        template: pr.template,
        text: pr.text,
        subtitle: pr.subtitle ?? null,
        x: pr.x,
        y: pr.y,
        rotation: 0,
        size: pr.size,
        style: pr.style,
      },
    ]);
  return (
    <div className="transcript">
      <div className="transcript-source">
        <div className="muted" style={{ fontSize: "var(--fs-sm)" }}>
          Bấm một mẫu để thêm tại playhead (dài 3 giây, đi theo clip khi cắt). Chỉnh chữ, màu, nền ở khung bên phải.
        </div>
        <div className="preset-grid">
          {presets === null && <div className="muted">Đang tải mẫu…</div>}
          {presets?.map((pr) => (
            <button
              key={pr.id}
              type="button"
              className="preset-tile"
              disabled={p.busy}
              title={pr.hint}
              onClick={() => add(pr)}
            >
              <span className="preset-view" aria-hidden="true">
                <span style={titleCss(pr.style, Math.min(260, Math.max(170, pr.size * 2.4)))}>
                  {pr.text}
                  {pr.subtitle && (
                    <span className="sub" style={{ display: "block", fontSize: "0.7em", fontWeight: 400 }}>
                      {pr.subtitle}
                    </span>
                  )}
                </span>
              </span>
              <span className="preset-label">{pr.label}</span>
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
  warnings,
}: {
  titles: PlacedTitle[];
  playheadMs: number;
  selectedId: string | null;
  onSelect: (id: string) => void;
  onContext?: (id: string, x: number, y: number) => void;
  run: (ops: Operation[]) => Promise<boolean>;
  /** title id → why it crosses the frame edge (from the backend's check) */
  warnings?: Map<string, string>;
}) {
  const shown = titles.filter((t) => t.start <= playheadMs && playheadMs < t.end);
  return (
    <div className="title-layer">
      {shown.map(({ title, start, end }) => {
        // E5d: an animated text moves around its place (the template's place when it has none)
        const anim = animState(title, playheadMs - start, end - start, REACH.text);
        const animated = isAnimated(title);
        const free = (title.x != null && title.y != null) || animated;
        const [tx, ty] = TEMPLATE_POS[title.template];
        const bx = title.x ?? tx;
        const by = title.y ?? ty;
        const size = title.size ?? TEMPLATE_SIZE[title.template];
        // template looks use Arial; sized like libass (see assFontScale)
        const fontSize = `${(size * assFontScale("Arial") * 100) / 1080}cqh`;
        const own = title.style ?? null;
        const boxed = title.width != null ? " boxed" : "";
        return (
          <FreeElement
            key={title.id}
            x={free ? bx + anim.dx : null}
            y={free ? by + anim.dy : null}
            rotation={title.rotation ?? 0}
            opacity={(title.opacity ?? 1) * anim.alpha}
            boxWidth={title.width ?? null}
            overflow={warnings?.has(title.id) ?? false}
            className={
              (own ? "title-own" : free ? `title-look ${title.template}` : `title-el ${title.template}`) + boxed
            }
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
                  ...(c.width !== undefined ? { width: c.width } : {}),
                } as Operation,
              ])
            }
          >
            <div style={anim.scale !== 1 ? { transform: `scale(${anim.scale})` } : undefined}>
              {own ? (
                <div style={titleCss(own, size)}>
                  {title.text}
                  {title.template === "lower_third" && title.subtitle && (
                    <div style={{ fontSize: "0.7em", fontWeight: 400 }}>{title.subtitle}</div>
                  )}
                </div>
              ) : (
                <>
                  <div style={free ? { fontSize } : undefined}>{title.text}</div>
                  {title.template === "lower_third" && title.subtitle && (
                    <div
                      className="sub"
                      style={free ? { fontSize: `${(size * 0.7 * assFontScale("Arial") * 100) / 1080}cqh` } : undefined}
                    >
                      {title.subtitle}
                    </div>
                  )}
                </>
              )}
            </div>
          </FreeElement>
        );
      })}
    </div>
  );
}
