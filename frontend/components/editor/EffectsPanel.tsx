"use client";

import type { Operation } from "@/lib/api";
import type { ClipLike, PlacedClip } from "@/lib/timeline-math";
import { fittingDuration, TRANSITION_LABEL, TRANSITIONS, type TransitionKind } from "@/lib/transitions";

/** Left panel "Hiệu ứng" (E5b): transitions, put on the chosen clip or on every join. Colour,
 * slow zoom and animations come in the next steps. Every change is a normal undoable edit. */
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
      <p className="muted fx-hint">Màu, bộ lọc, zoom chậm và hoạt ảnh sẽ có ở đây trong các bước sau.</p>
    </div>
  );
}
