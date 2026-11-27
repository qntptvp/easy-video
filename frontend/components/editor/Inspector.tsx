"use client";

import { useState } from "react";

import type { Asset, Operation, Timeline } from "@/lib/api";
import { formatMs, type PlacedClip } from "@/lib/timeline-math";

import { FIT_CHOICES, FPS_CHOICES, lengthWarning, platformOf, PLATFORMS, type Fit } from "@/lib/platforms";

type Props = {
  timeline: Timeline;
  selected: PlacedClip | undefined;
  clipCount: number;
  durationMs: number;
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

function ClipFrame({ clip, run }: { clip: PlacedClip["clip"]; run: Props["run"] }) {
  // local value while dragging; one operation when released
  const [v, setV] = useState(clip.frame_x ?? 0.5);
  const commit = () => {
    if (v !== (clip.frame_x ?? 0.5)) void run([{ op: "set_clip_frame", clip_id: clip.id, frame_x: v }]);
  };
  return (
    <label className="row" title="Khung đầu ra hẹp hơn hình: chọn phần nào của hình được giữ lại">
      Vị trí khung
      <input
        type="range"
        min={0}
        max={1}
        step={0.01}
        value={v}
        onChange={(e) => setV(Number(e.target.value))}
        onPointerUp={commit}
        onKeyUp={commit}
        style={{ flex: 1 }}
      />
      <span className="mono muted" style={{ width: 34 }}>
        {v < 0.34 ? "trái" : v > 0.66 ? "phải" : "giữa"}
      </span>
    </label>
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

export default function Inspector({ timeline, selected, clipCount, durationMs, playheadMs, assets, run }: Props) {
  const out = timeline.output;
  const fit = (out.fit ?? "contain") as Fit;
  const platform = platformOf(out);
  const fpsIndex = FPS_CHOICES.findIndex((f) => f.fps.num === out.fps.num && f.fps.den === out.fps.den);
  const warning = lengthWarning(platform, durationMs);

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
          {fit === "cover" && (
            <ClipFrame key={`${selected.clip.id}:${selected.clip.frame_x ?? 0.5}`} clip={selected.clip} run={run} />
          )}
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
      <div className="list">
        <label className="row">
          Nền tảng
          <select
            value={platform?.id ?? ""}
            onChange={(e) => {
              const p = PLATFORMS.find((x) => x.id === e.target.value);
              if (p) void run([{ op: "set_output", width: p.width, height: p.height, fit: p.fit }]);
            }}
            style={{ flex: 1 }}
          >
            {!platform && (
              <option value="">
                {out.width}×{out.height}
              </option>
            )}
            {PLATFORMS.map((p) => (
              <option key={p.id} value={p.id}>
                {p.label}
              </option>
            ))}
          </select>
        </label>
        <label className="row">
          Khung hình/giây
          <select
            value={fpsIndex}
            onChange={(e) => {
              const f = FPS_CHOICES[Number(e.target.value)];
              if (f) void run([{ op: "set_output", fps: f.fps }]);
            }}
          >
            {fpsIndex === -1 && <option value={-1}>{(out.fps.num / out.fps.den).toFixed(3)}</option>}
            {FPS_CHOICES.map((f, i) => (
              <option key={f.label} value={i}>
                {f.label}
              </option>
            ))}
          </select>
        </label>
        <label className="row" title={FIT_CHOICES.find((f) => f.fit === fit)?.hint}>
          Hình khác tỷ lệ
          <select
            value={fit}
            onChange={(e) => void run([{ op: "set_output", fit: e.target.value as Fit }])}
            style={{ flex: 1 }}
          >
            {FIT_CHOICES.map((f) => (
              <option key={f.fit} value={f.fit}>
                {f.label}
              </option>
            ))}
          </select>
        </label>
        {fit === "cover" && <div className="muted">Chọn một clip để chỉnh vị trí khung của clip đó.</div>}
        {warning && <div className="error">{warning}</div>}
      </div>
    </aside>
  );
}
