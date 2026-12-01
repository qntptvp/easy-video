"use client";

import type { Operation } from "@/lib/api";
import { COLOR_PRESETS, colorPresetOf, cssFilter, ZOOM_PRESETS, zoomPresetOf, type ClipEffects } from "@/lib/effects";
import type { ClipLike, PlacedClip } from "@/lib/timeline-math";
import { fittingDuration, TRANSITION_LABEL, TRANSITIONS, type TransitionKind } from "@/lib/transitions";

/** Left panel "Hiệu ứng" (E5b, E5c): transitions (on the chosen clip or on every join), colour
 * filters and slow zoom for the chosen clip (animations: in the inspector). Every change is undoable. */
export default function EffectsPanel({
  placed,
  selected,
  busy,
  run,
}: {
  placed: PlacedClip[];
  selected: PlacedClip | undefined;
  busy: boolean;
  run: (ops: Operation[]) => Promise<boolean>;
}) {
  const prev: ClipLike | undefined = selected && selected.index > 0 ? placed[selected.index - 1].clip : undefined;
  const fits = selected && prev ? fittingDuration(prev, selected.clip) : null;
  const current = selected?.clip.transition_in?.kind as TransitionKind | undefined;
  const joins = placed.slice(1).filter((p) => fittingDuration(placed[p.index - 1].clip, p.clip) !== null);

  const onSelected = (kind: TransitionKind | null) =>
    selected &&
    void run([
      {
        op: "set_transition",
        clip_id: selected.clip.id,
        kind,
        duration_ms: selected.clip.transition_in?.duration_ms ?? fits ?? 100,
      },
    ]);
  const fx = ((selected?.clip as { effects?: ClipEffects | null } | undefined)?.effects ?? {}) as ClipEffects;
  const setFx = (patch: Partial<ClipEffects>) =>
    selected && void run([{ op: "set_clip_effects", clip_id: selected.clip.id, effects: { ...fx, ...patch } }]);
  const colorNow = colorPresetOf(fx);
  const zoomNow = zoomPresetOf(fx);
  const onAll = (kind: TransitionKind) =>
    void run(
      joins.map((p) => ({
        op: "set_transition" as const,
        clip_id: p.clip.id,
        kind,
        duration_ms: fittingDuration(placed[p.index - 1].clip, p.clip) ?? 100,
      })),
    );

  return (
    <div className="fx-panel">
      <h3 className="fx-title">Chuyển cảnh</h3>
      <p className="muted fx-hint">
        {!selected
          ? "Chọn một clip trên timeline: chuyển cảnh đặt vào chỗ nối giữa clip đó và clip trước."
          : selected.index === 0
            ? "Clip đầu tiên không có clip nào trước nó. Chọn clip thứ hai trở đi."
            : fits === null && !current
              ? "Hai clip ở chỗ nối này quá ngắn để chuyển cảnh."
              : `Clip ${selected.index + 1}: ${current ? `đang là "${TRANSITION_LABEL[current]}"` : "đang cắt thẳng"}. Video ngắn đi bằng thời lượng chuyển cảnh.`}
      </p>
      <div className="fx-grid">
        {TRANSITIONS.map((t) => (
          <button
            key={t.kind}
            type="button"
            className={`fx-card fx-${t.kind}`}
            aria-pressed={current === t.kind}
            disabled={busy || fits === null}
            title={t.hint}
            onClick={() => onSelected(t.kind)}
          >
            <span className="fx-thumb" aria-hidden="true">
              <span className="fx-a" />
              <span className="fx-b" />
            </span>
            {t.label}
          </button>
        ))}
      </div>
      <div className="fx-actions">
        <button type="button" disabled={busy || !current} onClick={() => onSelected(null)}>
          Bỏ chuyển cảnh (cắt thẳng)
        </button>
        {current && (
          <button
            type="button"
            disabled={busy || joins.length < 2}
            title="Đặt cùng kiểu cho mọi chỗ nối đủ dài; hoàn tác được"
            onClick={() => onAll(current)}
          >
            Dùng &quot;{TRANSITION_LABEL[current]}&quot; cho mọi chỗ nối ({joins.length})
          </button>
        )}
      </div>
      <h3 className="fx-title">Bộ lọc màu</h3>
      {!selected && <p className="muted fx-hint">Chọn một clip để đổi màu của nó.</p>}
      <div className="fx-grid">
        {COLOR_PRESETS.map((x) => (
          <button
            key={x.key}
            type="button"
            className="fx-card"
            aria-pressed={colorNow === x.key}
            disabled={busy || !selected}
            onClick={() =>
              colorNow === x.key
                ? setFx({ color: null, vignette: 0 })
                : setFx({ color: x.color, vignette: x.vignette ?? fx.vignette ?? 0 })
            }
          >
            <span
              className="fx-thumb fx-photo"
              aria-hidden="true"
              style={{ filter: cssFilter({ color: x.color }, 60) }}
            />
            {x.label}
          </button>
        ))}
      </div>
      <h3 className="fx-title">Zoom chậm</h3>
      <div className="fx-list">
        {ZOOM_PRESETS.map((x) => (
          <button
            key={x.key}
            type="button"
            aria-pressed={zoomNow === x.key}
            disabled={busy || !selected}
            title="Từ khung đầu tới khung cuối của clip; hợp với cảnh đứng yên, ảnh món ăn"
            onClick={() => setFx({ zoom: zoomNow === x.key ? null : x.zoom })}
          >
            {x.label}
          </button>
        ))}
      </div>
      <p className="muted fx-hint">
        Bấm lại vào ô đang chọn để bỏ. Hoạt ảnh vào/ra của chữ và ảnh: chọn chữ hoặc ảnh đó, xem nhóm Hoạt ảnh ở khung
        thuộc tính.
      </p>
    </div>
  );
}
