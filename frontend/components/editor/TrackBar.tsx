"use client";

import type { Operation, Schemas } from "@/lib/api";
import { formatMs } from "@/lib/timeline-math";

import Field from "@/components/ui/Field";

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

export default function TrackBar({ tracks, selectedItemId, assetName, run, onItemDeleted, startOf }: Props) {
  let selected: { track: Track; item: Item } | undefined;
  for (const t of tracks) for (const i of t.items ?? []) if (i.id === selectedItemId) selected = { track: t, item: i };

  return (
    <>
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
                  <Field
                    label="Góc"
                    unit="°"
                    min={-180}
                    max={180}
                    decimals={1}
                    hint="Góc xoay, độ (theo chiều kim đồng hồ)"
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
                <Field
                  label="Độ đậm"
                  unit="%"
                  min={5}
                  max={100}
                  decimals={0}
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
              )}
            </>
          )}
          <Field
            label="Âm lượng"
            unit="dB"
            min={-60}
            max={12}
            step={0.5}
            decimals={1}
            value={selected.item.volume_db ?? 0}
            onCommit={(v) => void run([{ op: "set_item_audio", item_id: selected.item.id, volume_db: v }])}
          />
          <Field
            label="Fade vào"
            unit="s"
            min={0}
            step={0.1}
            value={(selected.item.fade_in_ms ?? 0) / 1000}
            onCommit={(v) =>
              void run([{ op: "set_item_audio", item_id: selected.item.id, fade_in_ms: Math.round(v * 1000) }])
            }
          />
          <Field
            label="Fade ra"
            unit="s"
            min={0}
            step={0.1}
            value={(selected.item.fade_out_ms ?? 0) / 1000}
            onCommit={(v) =>
              void run([{ op: "set_item_audio", item_id: selected.item.id, fade_out_ms: Math.round(v * 1000) }])
            }
          />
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
