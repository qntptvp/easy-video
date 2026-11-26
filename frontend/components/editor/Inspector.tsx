"use client";

import { useState } from "react";

import type { Asset, Operation, Timeline } from "@/lib/api";
import { formatMs, type PlacedClip } from "@/lib/timeline-math";

const OUTPUT_PRESETS = [
  { label: "1080p 30", width: 1920, height: 1080, fps: { num: 30, den: 1 } },
  { label: "1080p 29.97", width: 1920, height: 1080, fps: { num: 30000, den: 1001 } },
  { label: "1080p 60", width: 1920, height: 1080, fps: { num: 60, den: 1 } },
  { label: "1080p 25", width: 1920, height: 1080, fps: { num: 25, den: 1 } },
  { label: "1440p 30", width: 2560, height: 1440, fps: { num: 30, den: 1 } },
  { label: "4K 30", width: 3840, height: 2160, fps: { num: 30, den: 1 } },
  { label: "720p 30", width: 1280, height: 720, fps: { num: 30, den: 1 } },
  { label: "Dọc 1080×1920 30", width: 1080, height: 1920, fps: { num: 30, den: 1 } },
];

type Props = {
  timeline: Timeline;
  selected: PlacedClip | undefined;
  clipCount: number;
  playheadMs: number;
  assets: Map<string, Asset>;
  run: (ops: Operation[]) => Promise<boolean>;
};

const toSec = (ms: number) => (ms / 1000).toFixed(3);
const toMs = (s: string) => Math.round(parseFloat(s.replace(",", ".")) * 1000);

function TrimForm({ clip, run }: { clip: PlacedClip["clip"]; run: Props["run"] }) {
  // keyed by clip id + range in the parent, so it resets whenever the clip changes
  const [inS, setInS] = useState(toSec(clip.in_ms));
  const [outS, setOutS] = useState(toSec(clip.out_ms));
  return (
    <form
      className="list"
      onSubmit={(e) => {
        e.preventDefault();
        void run([{ op: "trim_clip", clip_id: clip.id, in_ms: toMs(inS), out_ms: toMs(outS) }]);
      }}
    >
      <label className="row">
        Vào (giây nguồn)
        <input className="mono" value={inS} onChange={(e) => setInS(e.target.value)} style={{ width: 110 }} />
      </label>
      <label className="row">
        Ra (giây nguồn)
        <input className="mono" value={outS} onChange={(e) => setOutS(e.target.value)} style={{ width: 110 }} />
      </label>
      <button type="submit">Áp dụng trim</button>
    </form>
  );
}

function ClipVolume({ clip, run }: { clip: PlacedClip["clip"]; run: Props["run"] }) {
  const [text, setText] = useState(String(clip.volume_db ?? 0));
  const commit = () => {
    const v = parseFloat(text.replace(",", "."));
    if (Number.isFinite(v) && v !== (clip.volume_db ?? 0))
      void run([{ op: "set_clip_volume", clip_id: clip.id, volume_db: v }]);
  };
  return (
    <label className="row" title="dB: 0 = giữ nguyên, −6 ≈ nhỏ một nửa, tối đa +12">
      Âm lượng clip
      <input
        className="mono"
        style={{ width: 70 }}
        value={text}
        onChange={(e) => setText(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
      />
      dB
    </label>
  );
}

export default function Inspector({ timeline, selected, clipCount, playheadMs, assets, run }: Props) {
  const out = timeline.output;
  const presetIndex = OUTPUT_PRESETS.findIndex(
    (p) => p.width === out.width && p.height === out.height && p.fps.num === out.fps.num && p.fps.den === out.fps.den,
  );

  const playheadInside = selected && playheadMs > selected.start && playheadMs < selected.end;
  const sourceAtPlayhead = selected ? selected.clip.in_ms + (playheadMs - selected.start) : 0;

  return (
    <aside className="panel side">
      <h2>Clip đang chọn</h2>
      {!selected && <div className="muted">Bấm vào một clip trên timeline.</div>}
      {selected && (
        <div className="list">
          <div>
            <div className="asset-name">{assets.get(selected.clip.asset_id)?.original_name}</div>
            <div className="muted mono">
              #{selected.index + 1} · timeline {formatMs(selected.start)} → {formatMs(selected.end)}
            </div>
          </div>
          <TrimForm
            key={`${selected.clip.id}:${selected.clip.in_ms}:${selected.clip.out_ms}`}
            clip={selected.clip}
            run={run}
          />
          <ClipVolume key={`${selected.clip.id}:${selected.clip.volume_db ?? 0}`} clip={selected.clip} run={run} />
          <div className="row">
            <button
              disabled={!playheadInside}
              title="Bỏ phần đầu clip, tới playhead"
              onClick={() => void run([{ op: "trim_clip", clip_id: selected.clip.id, in_ms: sourceAtPlayhead }])}
            >
              Cắt đầu tới playhead
            </button>
            <button
              disabled={!playheadInside}
              title="Bỏ phần cuối clip, từ playhead"
              onClick={() => void run([{ op: "trim_clip", clip_id: selected.clip.id, out_ms: sourceAtPlayhead }])}
            >
              Cắt đuôi từ playhead
            </button>
          </div>
          <div className="row">
            <button
              disabled={selected.index === 0}
              onClick={() => void run([{ op: "move_clip", clip_id: selected.clip.id, to_index: selected.index - 1 }])}
            >
              ◀ Lên trước
            </button>
            <button
              disabled={selected.index >= clipCount - 1}
              onClick={() => void run([{ op: "move_clip", clip_id: selected.clip.id, to_index: selected.index + 1 }])}
            >
              Ra sau ▶
            </button>
            <button className="danger" onClick={() => void run([{ op: "delete_clip", clip_id: selected.clip.id }])}>
              Xoá clip
            </button>
          </div>
        </div>
      )}

      <h2 style={{ marginTop: 20 }}>Đầu ra</h2>
      <select
        value={presetIndex}
        onChange={(e) => {
          const p = OUTPUT_PRESETS[Number(e.target.value)];
          if (p) void run([{ op: "set_output", width: p.width, height: p.height, fps: p.fps }]);
        }}
      >
        {presetIndex === -1 && (
          <option value={-1}>
            {out.width}×{out.height} @ {(out.fps.num / out.fps.den).toFixed(3)}
          </option>
        )}
        {OUTPUT_PRESETS.map((p, i) => (
          <option key={p.label} value={i}>
            {p.label}
          </option>
        ))}
      </select>
    </aside>
  );
}
