"use client";

import { useState } from "react";

import type { Operation, Schemas } from "@/lib/api";
import { formatMs } from "@/lib/timeline-math";

type Track = Schemas["Track"];
type Item = Schemas["TrackItem"];

type Props = {
  tracks: Track[];
  selectedItemId: string | null;
  assetName: (assetId: string) => string;
  run: (ops: Operation[]) => Promise<boolean>;
  onItemDeleted: () => void;
  startOf: (item: Item) => number;
};

/** A number field that commits on Enter / blur (one operation per change, not per keystroke). */
function NumField(p: { value: number; step?: number; width?: number; onCommit: (v: number) => void; title?: string }) {
  const [text, setText] = useState(String(p.value));
  const [seen, setSeen] = useState(p.value);
  if (seen !== p.value) {
    setSeen(p.value);
    setText(String(p.value));
  }
  const commit = () => {
    const v = parseFloat(text.replace(",", "."));
    if (Number.isFinite(v) && v !== p.value) p.onCommit(v);
    else setText(String(p.value));
  };
  return (
    <input
      className="mono"
      title={p.title}
      style={{ width: p.width ?? 56 }}
      value={text}
      onChange={(e) => setText(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
    />
  );
}

export default function TrackBar({ tracks, selectedItemId, assetName, run, onItemDeleted, startOf }: Props) {
  let selected: { track: Track; item: Item } | undefined;
  for (const t of tracks) for (const i of t.items ?? []) if (i.id === selectedItemId) selected = { track: t, item: i };

  return (
    <>
      {tracks.map((t, n) => (
        <div key={t.id} className="tl-tools track-bar">
          <strong>
            {t.kind === "video" ? "▣" : "♪"} {t.name || `Track ${n + 1}`}
          </strong>
          <label className="row">
            <input
              type="checkbox"
              checked={!!t.muted}
              onChange={(e) =>
                void run([{ op: "set_track", track_id: t.id, ducking_off: false, muted: e.target.checked }])
              }
            />
            tắt tiếng
          </label>
          <label className="row">
            âm lượng
            <NumField
              value={t.volume_db ?? 0}
              title="dB: 0 = giữ nguyên, −6 ≈ nhỏ một nửa"
              onCommit={(v) => void run([{ op: "set_track", track_id: t.id, ducking_off: false, volume_db: v }])}
            />
            dB
          </label>
          <label
            className="row"
            style={t.kind === "video" ? { display: "none" } : undefined}
            title="Tự hạ nhạc khi có lời nói ở mạch chính (dùng kết quả phân tích lời nói)"
          >
            <input
              type="checkbox"
              checked={!!t.ducking}
              onChange={(e) =>
                void run([
                  e.target.checked
                    ? {
                        op: "set_track",
                        track_id: t.id,
                        ducking_off: false,
                        ducking: { under_speech_db: -12, fade_ms: 300 },
                      }
                    : { op: "set_track", track_id: t.id, ducking_off: true },
                ])
              }
            />
            hạ nhạc khi có lời nói
          </label>
          {t.ducking && (
            <label className="row">
              <NumField
                value={t.ducking.under_speech_db ?? -10}
                onCommit={(v) =>
                  void run([
                    {
                      op: "set_track",
                      track_id: t.id,
                      ducking_off: false,
                      ducking: { under_speech_db: v, fade_ms: t.ducking?.fade_ms ?? 300 },
                    },
                  ])
                }
              />
              dB
            </label>
          )}
          <span style={{ flex: 1 }} />
          <button className="danger" onClick={() => void run([{ op: "remove_track", track_id: t.id }])}>
            Xoá track
          </button>
        </div>
      ))}
      {selected && (
        <div className="tl-tools track-bar">
          <strong>
            {selected.track.kind === "video" ? (selected.item.transform ? "Lớp phủ" : "Cảnh chèn") : "Đoạn nhạc"}:{" "}
            {assetName(selected.item.asset_id)}
          </strong>
          <span className="muted mono">
            {formatMs(startOf(selected.item))} →{" "}
            {formatMs(startOf(selected.item) + selected.item.out_ms - selected.item.in_ms)}
            {selected.item.anchor ? " · gắn vào clip" : ""}
          </span>
          {selected.track.kind === "video" && (
            <>
              <button
                title="Chuyển giữa phủ kín khung và lớp phủ nhỏ (kéo trên preview)"
                onClick={() =>
                  void run([
                    {
                      op: "set_item_transform",
                      item_id: selected.item.id,
                      transform: selected.item.transform
                        ? null
                        : { x: 0.82, y: 0.2, scale: 0.28, opacity: 1, rotation: 0, flip_h: false, flip_v: false },
                    },
                  ])
                }
              >
                {selected.item.transform ? "▣ Thành toàn khung" : "◳ Thành lớp phủ"}
              </button>
              {selected.item.transform && (
                <>
                  <label className="row" title="Góc xoay, độ (theo chiều kim đồng hồ)">
                    góc
                    <NumField
                      value={selected.item.transform.rotation ?? 0}
                      onCommit={(v) =>
                        void run([
                          {
                            op: "set_item_transform",
                            item_id: selected.item.id,
                            transform: { ...selected.item.transform!, rotation: Math.max(-180, Math.min(180, v)) },
                          },
                        ])
                      }
                    />
                    °
                  </label>
                  <button
                    title="Lật ngang"
                    onClick={() =>
                      void run([
                        {
                          op: "set_item_transform",
                          item_id: selected.item.id,
                          transform: { ...selected.item.transform!, flip_h: !selected.item.transform!.flip_h },
                        },
                      ])
                    }
                  >
                    ⇋ lật ngang
                  </button>
                  <button
                    title="Lật dọc"
                    onClick={() =>
                      void run([
                        {
                          op: "set_item_transform",
                          item_id: selected.item.id,
                          transform: { ...selected.item.transform!, flip_v: !selected.item.transform!.flip_v },
                        },
                      ])
                    }
                  >
                    ⇵ lật dọc
                  </button>
                </>
              )}
              {selected.item.transform && (
                <label className="row" title="Độ đậm của lớp phủ">
                  độ đậm
                  <NumField
                    value={Math.round((selected.item.transform.opacity ?? 1) * 100)}
                    onCommit={(v) =>
                      void run([
                        {
                          op: "set_item_transform",
                          item_id: selected.item.id,
                          transform: { ...selected.item.transform!, opacity: Math.min(1, Math.max(0.05, v / 100)) },
                        },
                      ])
                    }
                  />
                  %
                </label>
              )}
            </>
          )}
          <label className="row">
            âm lượng
            <NumField
              value={selected.item.volume_db ?? 0}
              onCommit={(v) => void run([{ op: "set_item_audio", item_id: selected.item.id, volume_db: v }])}
            />
            dB
          </label>
          <label className="row">
            fade vào
            <NumField
              value={(selected.item.fade_in_ms ?? 0) / 1000}
              onCommit={(v) =>
                void run([{ op: "set_item_audio", item_id: selected.item.id, fade_in_ms: Math.round(v * 1000) }])
              }
            />
            s
          </label>
          <label className="row">
            fade ra
            <NumField
              value={(selected.item.fade_out_ms ?? 0) / 1000}
              onCommit={(v) =>
                void run([{ op: "set_item_audio", item_id: selected.item.id, fade_out_ms: Math.round(v * 1000) }])
              }
            />
            s
          </label>
          <span style={{ flex: 1 }} />
          <button
            className="danger"
            onClick={() =>
              void run([{ op: "delete_item", item_id: selected.item.id }]).then((ok) => ok && onItemDeleted())
            }
          >
            Xoá đoạn này
          </button>
        </div>
      )}
    </>
  );
}
