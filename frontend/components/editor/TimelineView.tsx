"use client";

import { useRef, useState } from "react";

import type { Asset } from "@/lib/api";
import { assetColor, clamp, formatMs, type PlacedClip } from "@/lib/timeline-math";

type Props = {
  placed: PlacedClip[];
  durationMs: number;
  playheadMs: number;
  markIn: number | null;
  markOut: number | null;
  selectedId: string | null;
  pxPerSec: number;
  assets: Map<string, Asset>;
  onSeek: (ms: number) => void;
  onSelect: (clipId: string | null) => void;
  onMove: (clipId: string, toIndex: number) => void;
};

function tickStep(pxPerSec: number): number {
  // choose a tick spacing (seconds) that leaves ~80px between labels
  const steps = [0.1, 0.25, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600];
  return steps.find((s) => s * pxPerSec >= 80) ?? 600;
}

export default function TimelineView(p: Props) {
  const scrollRef = useRef<HTMLDivElement>(null);
  const [dragId, setDragId] = useState<string | null>(null);
  const [dropIndex, setDropIndex] = useState<number | null>(null);
  const scrubbing = useRef(false);

  const pxPerMs = p.pxPerSec / 1000;
  const widthPx = Math.max(p.durationMs * pxPerMs + 200, 0);
  const step = tickStep(p.pxPerSec);
  const ticks: number[] = [];
  for (let i = 0; i * step <= p.durationMs / 1000 + step; i++) ticks.push(i * step);
  const tickLabel = (sec: number) => {
    const s = formatMs(Math.round(sec * 1000));
    return step < 1 ? s : s.slice(0, -4); // drop ".mmm" when ticks are whole seconds
  };

  const msAtEvent = (e: React.PointerEvent | React.MouseEvent) => {
    const el = scrollRef.current;
    if (!el) return 0;
    const x = e.clientX - el.getBoundingClientRect().left + el.scrollLeft;
    return clamp(Math.round(x / pxPerMs), 0, p.durationMs);
  };

  const markLo = p.markIn !== null && p.markOut !== null ? Math.min(p.markIn, p.markOut) : null;
  const markHi = p.markIn !== null && p.markOut !== null ? Math.max(p.markIn, p.markOut) : null;

  return (
    <div className="tl-scroll" ref={scrollRef}>
      <div className="tl-inner" style={{ width: widthPx }}>
        <div
          className="tl-ruler"
          onPointerDown={(e) => {
            scrubbing.current = true;
            (e.target as Element).setPointerCapture(e.pointerId);
            p.onSeek(msAtEvent(e));
          }}
          onPointerMove={(e) => scrubbing.current && p.onSeek(msAtEvent(e))}
          onPointerUp={() => (scrubbing.current = false)}
        >
          {ticks.map((t) => (
            <div key={t} className="tl-tick" style={{ left: t * p.pxPerSec }}>
              {tickLabel(t)}
            </div>
          ))}
        </div>

        <div
          className="tl-track"
          onClick={(e) => {
            if (e.target === e.currentTarget) {
              p.onSelect(null);
              p.onSeek(msAtEvent(e));
            }
          }}
        >
          {p.placed.map((pc) => {
            const asset = p.assets.get(pc.clip.asset_id);
            const classes = ["tl-clip"];
            if (pc.clip.id === p.selectedId) classes.push("selected");
            if (dropIndex === pc.index && dragId && dragId !== pc.clip.id) classes.push("drop-target");
            return (
              <div
                key={pc.clip.id}
                className={classes.join(" ")}
                style={{
                  left: pc.start * pxPerMs,
                  width: Math.max((pc.end - pc.start) * pxPerMs, 2),
                  background: assetColor(pc.clip.asset_id),
                }}
                title={`${asset?.original_name ?? pc.clip.asset_id}\nnguồn ${formatMs(pc.clip.in_ms)} → ${formatMs(pc.clip.out_ms)}\nkéo thả để đổi thứ tự`}
                draggable
                onDragStart={(e) => {
                  setDragId(pc.clip.id);
                  e.dataTransfer.effectAllowed = "move";
                  e.dataTransfer.setData("text/plain", pc.clip.id);
                }}
                onDragOver={(e) => {
                  e.preventDefault();
                  setDropIndex(pc.index);
                }}
                onDragLeave={() => setDropIndex((d) => (d === pc.index ? null : d))}
                onDrop={(e) => {
                  e.preventDefault();
                  const id = e.dataTransfer.getData("text/plain");
                  setDropIndex(null);
                  setDragId(null);
                  if (id && id !== pc.clip.id) p.onMove(id, pc.index);
                }}
                onDragEnd={() => {
                  setDragId(null);
                  setDropIndex(null);
                }}
                onClick={(e) => {
                  p.onSelect(pc.clip.id);
                  p.onSeek(msAtEvent(e));
                }}
              >
                <div>{asset?.original_name ?? pc.clip.asset_id}</div>
                <div style={{ opacity: 0.8 }}>{formatMs(pc.end - pc.start)}</div>
              </div>
            );
          })}
        </div>

        {markLo !== null && markHi !== null && (
          <div className="tl-mark" style={{ left: markLo * pxPerMs, width: (markHi - markLo) * pxPerMs }} />
        )}
        <div className="tl-playhead" style={{ left: p.playheadMs * pxPerMs }} />
      </div>
    </div>
  );
}
