"use client";

import { useRef, useState } from "react";

import type { Asset, Schemas } from "@/lib/api";
import {
  assetColor,
  clamp,
  cutOffsets,
  filmstripTiles,
  formatMs,
  placeWithOverride,
  silentOffsets,
  trimRange,
  type PlacedCaption,
  type PlacedClip,
  type ThumbSheet,
  type TrimSide,
} from "@/lib/timeline-math";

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
  onTrim: (clipId: string, range: { in_ms: number; out_ms: number }) => void;
  minClipMs: number;
  /** per asset, in source ms: speech segments and scene cuts (from local analysis) */
  analyses: Map<string, ClipAnalysis>;
  /** timeline ranges an automatic cut would remove (dry-run preview) */
  previewCuts: { start_ms: number; end_ms: number }[];
  tracks: Schemas["Track"][];
  selectedItemId: string | null;
  onSelectItem: (itemId: string | null) => void;
  onMoveItem: (itemId: string, atMs: number) => void;
  startOf: (item: Schemas["TrackItem"]) => number;
  captions: PlacedCaption<Schemas["Caption"]>[];
  captionsMuted: boolean;
  selectedCaptionId: string | null;
  onSelectCaption: (id: string | null) => void;
  onMoveCaption: (id: string, atMs: number) => void;
  titles: { title: Schemas["Title"]; start: number; end: number }[];
  selectedTitleId: string | null;
  onSelectTitle: (id: string | null) => void;
  onMoveTitle: (id: string, atMs: number) => void;
};

type ItemDrag = { itemId: string; startX: number; origMs: number; deltaMs: number };

export type ClipAnalysis = {
  speech?: [number, number][];
  scenes?: number[];
  thumbs?: { sheet: ThumbSheet; url: string };
};

const FILM_H = 46; // px height of the filmstrip inside a clip block

type TrimDrag = { clipId: string; side: TrimSide; startX: number; deltaMs: number };

function capture(e: React.PointerEvent): void {
  try {
    (e.target as Element).setPointerCapture(e.pointerId);
  } catch {
    // some pointer types (or synthetic events) cannot be captured; dragging still works
  }
}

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
  const [trim, setTrim] = useState<TrimDrag | null>(null);
  const [itemDrag, setItemDrag] = useState<ItemDrag | null>(null);
  const [capDrag, setCapDrag] = useState<ItemDrag | null>(null);
  const [titleDrag, setTitleDrag] = useState<ItemDrag | null>(null);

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

  // Dragging an edge by +d ms moves that edge's source time by +d: the in-point
  // rightwards shortens the clip, the out-point rightwards lengthens it.
  const trimmedRange = (pc: PlacedClip, t: TrimDrag) =>
    trimRange(
      pc.clip,
      t.side,
      t.deltaMs,
      p.assets.get(pc.clip.asset_id)?.ref?.duration_ms ?? pc.clip.out_ms,
      p.minClipMs,
    );

  // while an edge is dragged, show the clip and everything after it at the new positions
  const trimmedClip = trim ? p.placed.find((pc) => pc.clip.id === trim.clipId) : undefined;
  const shown =
    trim && trimmedClip
      ? placeWithOverride(
          p.placed.map((x) => x.clip),
          trim.clipId,
          trimmedRange(trimmedClip, trim),
        )
      : p.placed;

  const handle = (pc: PlacedClip, side: TrimSide) => (
    <div
      className={`tl-handle ${side}`}
      title={side === "in" ? "Kéo để đổi điểm vào" : "Kéo để đổi điểm ra"}
      onPointerDown={(e) => {
        e.stopPropagation();
        e.preventDefault();
        capture(e);
        setTrim({ clipId: pc.clip.id, side, startX: e.clientX, deltaMs: 0 });
      }}
      onPointerMove={(e) => {
        if (trim && trim.clipId === pc.clip.id && trim.side === side) {
          setTrim({ ...trim, deltaMs: (e.clientX - trim.startX) / pxPerMs });
        }
      }}
      onPointerUp={() => {
        if (!trim) return;
        const original = p.placed.find((x) => x.clip.id === trim.clipId) ?? pc;
        const r = trimmedRange(original, trim);
        setTrim(null);
        // compare with the ORIGINAL clip: `pc` comes from the live (already trimmed) preview
        if (r.in_ms !== original.clip.in_ms || r.out_ms !== original.clip.out_ms) p.onTrim(original.clip.id, r);
      }}
      onClick={(e) => e.stopPropagation()}
    />
  );

  const markLo = p.markIn !== null && p.markOut !== null ? Math.min(p.markIn, p.markOut) : null;
  const markHi = p.markIn !== null && p.markOut !== null ? Math.max(p.markIn, p.markOut) : null;

  return (
    <div className="tl-scroll" ref={scrollRef}>
      <div className="tl-inner" style={{ width: widthPx }}>
        <div
          className="tl-ruler"
          onPointerDown={(e) => {
            scrubbing.current = true;
            capture(e);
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
          {shown.map((pc) => {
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
                draggable={!trim}
                onDragStart={(e) => {
                  if (trim) return e.preventDefault();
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
                {(() => {
                  const an = p.analyses.get(pc.clip.asset_id);
                  return (
                    <>
                      {an?.thumbs &&
                        filmstripTiles(pc.clip, pxPerMs, an.thumbs.sheet, FILM_H).map((t) => (
                          <div
                            key={`f${t.left}`}
                            className="tl-film"
                            style={{
                              left: t.left,
                              width: t.width,
                              height: FILM_H,
                              backgroundImage: `url(${an.thumbs!.url})`,
                              backgroundSize: `${an.thumbs!.sheet.cols * t.width}px ${an.thumbs!.sheet.rows * FILM_H}px`,
                              backgroundPosition: `-${(t.k % an.thumbs!.sheet.cols) * t.width}px -${Math.floor(t.k / an.thumbs!.sheet.cols) * FILM_H}px`,
                            }}
                          />
                        ))}
                      {an?.speech &&
                        silentOffsets(pc.clip, an.speech).map(([a, b]) => (
                          <div
                            key={`s${a}`}
                            className="tl-silence"
                            style={{ left: a * pxPerMs, width: (b - a) * pxPerMs }}
                          />
                        ))}
                      {an?.scenes &&
                        cutOffsets(pc.clip, an.scenes).map((t) => (
                          <div key={`c${t}`} className="tl-scene" style={{ left: t * pxPerMs }} />
                        ))}
                    </>
                  );
                })()}
                {handle(pc, "in")}
                <div>{asset?.original_name ?? pc.clip.asset_id}</div>
                <div style={{ opacity: 0.8 }}>{formatMs(pc.end - pc.start)}</div>
                {handle(pc, "out")}
              </div>
            );
          })}
        </div>

        {p.tracks.map((track, n) => (
          <div
            key={track.id}
            className={`tl-lane ${track.kind}${track.muted && track.kind === "audio" ? " muted" : ""}`}
            onClick={(e) => e.target === e.currentTarget && p.onSelectItem(null)}
          >
            <span className="tl-lane-name">
              {track.kind === "video" ? "▣" : "♪"} {track.name || `Track ${n + 1}`}
            </span>
            {(track.items ?? []).map((item) => {
              const dragging = itemDrag?.itemId === item.id;
              const base = p.startOf(item);
              const start = dragging ? Math.max(0, base + itemDrag.deltaMs) : base;
              return (
                <div
                  key={item.id}
                  className={`tl-item${item.id === p.selectedItemId ? " selected" : ""}`}
                  style={{ left: start * pxPerMs, width: Math.max((item.out_ms - item.in_ms) * pxPerMs, 4) }}
                  title={`${p.assets.get(item.asset_id)?.original_name ?? item.asset_id}\n${item.anchor ? "gắn vào clip — đi theo khi cắt" : "vị trí cố định"} · kéo để dời`}
                  onPointerDown={(e) => {
                    e.stopPropagation();
                    capture(e);
                    p.onSelectItem(item.id);
                    setItemDrag({ itemId: item.id, startX: e.clientX, origMs: base, deltaMs: 0 });
                  }}
                  onPointerMove={(e) => {
                    if (itemDrag?.itemId === item.id) {
                      setItemDrag({ ...itemDrag, deltaMs: (e.clientX - itemDrag.startX) / pxPerMs });
                    }
                  }}
                  onPointerUp={() => {
                    if (!itemDrag) return;
                    const at = Math.max(0, Math.round(itemDrag.origMs + itemDrag.deltaMs));
                    setItemDrag(null);
                    if (at !== itemDrag.origMs) p.onMoveItem(item.id, at);
                  }}
                >
                  {p.assets.get(item.asset_id)?.original_name ?? item.asset_id}
                </div>
              );
            })}
          </div>
        ))}

        {p.captions.length > 0 && (
          <div
            className={`tl-lane caption${p.captionsMuted ? " muted" : ""}`}
            onClick={(e) => e.target === e.currentTarget && p.onSelectCaption(null)}
          >
            <span className="tl-lane-name">💬 Phụ đề{p.captionsMuted ? " (không in)" : ""}</span>
            {p.captions.map((c) => {
              const dragging = capDrag?.itemId === c.caption.id;
              const start = dragging ? Math.max(0, c.start + capDrag.deltaMs) : c.start;
              return (
                <div
                  key={c.caption.id}
                  className={`tl-item caption${c.caption.id === p.selectedCaptionId ? " selected" : ""}`}
                  style={{ left: start * pxPerMs, width: Math.max((c.end - c.start) * pxPerMs, 3) }}
                  title={`${c.caption.text}\ngắn vào clip — đi theo khi cắt · kéo để dời`}
                  onPointerDown={(e) => {
                    e.stopPropagation();
                    capture(e);
                    p.onSelectCaption(c.caption.id);
                    setCapDrag({ itemId: c.caption.id, startX: e.clientX, origMs: c.start, deltaMs: 0 });
                  }}
                  onPointerMove={(e) => {
                    if (capDrag?.itemId === c.caption.id) {
                      setCapDrag({ ...capDrag, deltaMs: (e.clientX - capDrag.startX) / pxPerMs });
                    }
                  }}
                  onPointerUp={() => {
                    if (!capDrag) return;
                    const at = Math.max(0, Math.round(capDrag.origMs + capDrag.deltaMs));
                    setCapDrag(null);
                    if (Math.abs(at - capDrag.origMs) >= 1) p.onMoveCaption(c.caption.id, at);
                    else p.onSeek(c.start);
                  }}
                >
                  {c.caption.text}
                </div>
              );
            })}
          </div>
        )}

        {p.titles.length > 0 && (
          <div className="tl-lane titles" onClick={(e) => e.target === e.currentTarget && p.onSelectTitle(null)}>
            <span className="tl-lane-name">T Chữ</span>
            {p.titles.map((t) => {
              const dragging = titleDrag?.itemId === t.title.id;
              const start = dragging ? Math.max(0, t.start + titleDrag.deltaMs) : t.start;
              return (
                <div
                  key={t.title.id}
                  className={`tl-item title${t.title.id === p.selectedTitleId ? " selected" : ""}`}
                  style={{ left: start * pxPerMs, width: Math.max((t.end - t.start) * pxPerMs, 3) }}
                  title={`${t.title.text}\ngắn vào clip — đi theo khi cắt · kéo để dời`}
                  onPointerDown={(e) => {
                    e.stopPropagation();
                    capture(e);
                    p.onSelectTitle(t.title.id);
                    setTitleDrag({ itemId: t.title.id, startX: e.clientX, origMs: t.start, deltaMs: 0 });
                  }}
                  onPointerMove={(e) => {
                    if (titleDrag?.itemId === t.title.id) {
                      setTitleDrag({ ...titleDrag, deltaMs: (e.clientX - titleDrag.startX) / pxPerMs });
                    }
                  }}
                  onPointerUp={() => {
                    if (!titleDrag) return;
                    const at = Math.max(0, Math.round(titleDrag.origMs + titleDrag.deltaMs));
                    setTitleDrag(null);
                    if (Math.abs(at - titleDrag.origMs) >= 1) p.onMoveTitle(t.title.id, at);
                    else p.onSeek(t.start);
                  }}
                >
                  {t.title.text}
                </div>
              );
            })}
          </div>
        )}

        {markLo !== null && markHi !== null && (
          <div className="tl-mark" style={{ left: markLo * pxPerMs, width: (markHi - markLo) * pxPerMs }} />
        )}
        {p.previewCuts.map((r) => (
          <div
            key={`p${r.start_ms}`}
            className="tl-cut-preview"
            style={{ left: r.start_ms * pxPerMs, width: (r.end_ms - r.start_ms) * pxPerMs }}
          />
        ))}
        <div className="tl-playhead" style={{ left: p.playheadMs * pxPerMs }} />
      </div>
    </div>
  );
}
