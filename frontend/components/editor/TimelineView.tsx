"use client";

import { Fragment, useRef, useState } from "react";

import type { Asset, Operation, Schemas } from "@/lib/api";
import { TRANSITION_LABEL, type TransitionKind } from "@/lib/transitions";
import {
  assetColor,
  clamp,
  cutOffsets,
  filmstripTiles,
  formatMs,
  placeWithOverride,
  silentOffsets,
  trimItemEdge,
  trimRange,
  trimSpanEdge,
  type EdgeSide,
  type ItemTrim,
  type PlacedCaption,
  type PlacedClip,
  type ThumbSheet,
  type TrimSide,
} from "@/lib/timeline-math";

import { Eye, EyeOff } from "lucide-react";

import { ASSET_DRAG, isAssetDrag, nearestBoundary } from "@/lib/dnd";

import IconButton from "@/components/ui/IconButton";

import { LaneHead, MainTrackControls, TrackHeader } from "./TrackHeader";

type Props = {
  placed: PlacedClip[];
  orderLocked: boolean; // main-track clips cannot be dragged to another place
  onToggleOrderLock: () => void;
  durationMs: number;
  playheadMs: number;
  markIn: number | null;
  markOut: number | null;
  selectedId: string | null;
  selectedIds: ReadonlySet<string>; // several clips (Ctrl/Shift+click)
  pxPerSec: number;
  assets: Map<string, Asset>;
  onSeek: (ms: number) => void;
  onSelect: (clipId: string | null, mod?: "toggle" | "range") => void;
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
  /** edge drags on secondary lanes (E4) */
  onTrimItem: (itemId: string, before: ItemTrim, after: ItemTrim) => void;
  onTrimSpan: (kind: "caption" | "title", id: string, before: Span, after: Span) => void;
  /** lane-header controls (track mute/volume/ducking/remove, captions burnt in or not) */
  run: (ops: Operation[]) => Promise<boolean>;
  /** a library file dropped on a lane (main: snapped to a clip boundary) */
  onDropAsset: (assetId: string, target: DropTarget, atMs: number) => void;
  /** right click on a block: the editor shows its menu at (x, y) */
  onContext: (target: CtxTarget, x: number, y: number) => void;
};

export type DropTarget = { kind: "main" } | { kind: "track"; trackId: string };
export type CtxTarget = { kind: "clip" | "item" | "caption" | "title"; id: string };

/** Width of the lane headers at the left (they stay in place while the lanes scroll). */
export const HEAD_W = 136;

type Span = { start: number; duration: number };
type EdgeDrag = { kind: "item" | "caption" | "title"; id: string; side: EdgeSide; startX: number; deltaMs: number };

type ItemDrag = { itemId: string; startX: number; origMs: number; deltaMs: number };

export type ClipAnalysis = {
  speech?: [number, number][];
  scenes?: number[];
  thumbs?: { sheet: ThumbSheet; url: string };
};

const FILM_H = 38; // px height of the filmstrip inside a clip block (main track: 72 px)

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
  const [edge, setEdge] = useState<EdgeDrag | null>(null);
  const [drop, setDrop] = useState<{ ms: number; key: string } | null>(null);

  /** A trim handle on one edge of a lane block; `onRelease` gets the final drag distance. */
  const edgeHandle = (kind: EdgeDrag["kind"], id: string, side: EdgeSide, onRelease: (deltaMs: number) => void) => (
    <div
      className={`tl-handle ${side === "start" ? "in" : "out"}`}
      title={side === "start" ? "Kéo để đổi điểm bắt đầu" : "Kéo để đổi điểm kết thúc"}
      onPointerDown={(e) => {
        e.stopPropagation();
        e.preventDefault();
        capture(e);
        setEdge({ kind, id, side, startX: e.clientX, deltaMs: 0 });
      }}
      onPointerMove={(e) => {
        if (edge && edge.id === id && edge.side === side)
          setEdge({ ...edge, deltaMs: (e.clientX - edge.startX) / pxPerMs });
      }}
      onPointerUp={(e) => {
        e.stopPropagation();
        if (!edge || edge.id !== id) return;
        const d = edge.deltaMs;
        setEdge(null);
        if (Math.abs(d) >= 1) onRelease(d);
      }}
      onClick={(e) => e.stopPropagation()}
    />
  );
  const edgeDelta = (id: string) => (edge && edge.id === id ? edge : null);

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
    const x = e.clientX - el.getBoundingClientRect().left + el.scrollLeft - HEAD_W;
    return clamp(Math.round(x / pxPerMs), 0, p.durationMs);
  };

  /** Timeline ms under the pointer, from the scroll box (null over the lane headers). */
  const msAtPointer = (e: React.PointerEvent): number | null => {
    const el = (e.currentTarget as Element).closest(".tl-scroll");
    if (!el) return null;
    const x = e.clientX - el.getBoundingClientRect().left + el.scrollLeft - HEAD_W;
    if (e.clientX - el.getBoundingClientRect().left < HEAD_W) return null;
    return clamp(Math.round(x / pxPerMs), 0, p.durationMs);
  };
  /** Empty space anywhere in the timeline: a click deselects and moves the playhead there,
   * a drag scrubs. Blocks (clips, items, captions, text) keep their own select/drag. */
  const emptyScrub = {
    onPointerDown: (e: React.PointerEvent) => {
      if (e.target !== e.currentTarget || e.button !== 0) return;
      const ms = msAtPointer(e);
      if (ms === null) return;
      p.onSelect(null);
      scrubbing.current = true;
      capture(e);
      p.onSeek(ms);
    },
    onPointerMove: (e: React.PointerEvent) => {
      if (!scrubbing.current) return;
      e.stopPropagation(); // the lane handles it; the outer area must not seek twice
      const ms = msAtPointer(e);
      if (ms !== null) p.onSeek(ms);
    },
    onPointerUp: () => {
      scrubbing.current = false;
    },
  };

  /** Accept library files on a lane: a green line shows where it will go. */
  const dropHandlers = (target: DropTarget) => {
    const key = target.kind === "main" ? "main" : target.trackId;
    // the scroll box is found from the event (no ref: these handlers are made while rendering)
    const at = (e: React.DragEvent) => {
      const el = (e.currentTarget as Element).closest(".tl-scroll");
      if (!el) return 0;
      const x = e.clientX - el.getBoundingClientRect().left + el.scrollLeft - HEAD_W;
      const raw = clamp(Math.round(x / pxPerMs), 0, p.durationMs);
      return target.kind === "main" ? nearestBoundary(p.placed, raw) : raw;
    };
    return {
      onDragOver: (e: React.DragEvent) => {
        if (!isAssetDrag([...e.dataTransfer.types])) return;
        e.preventDefault();
        e.dataTransfer.dropEffect = "copy";
        const ms = at(e);
        if (!drop || drop.ms !== ms || drop.key !== key) setDrop({ ms, key });
      },
      onDragLeave: (e: React.DragEvent) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDrop(null);
      },
      onDrop: (e: React.DragEvent) => {
        if (!isAssetDrag([...e.dataTransfer.types])) return;
        e.preventDefault();
        setDrop(null);
        const id = e.dataTransfer.getData(ASSET_DRAG);
        if (id) p.onDropAsset(id, target, at(e));
      },
    };
  };
  const context = (target: CtxTarget, select: () => void) => (e: React.MouseEvent) => {
    e.preventDefault();
    e.stopPropagation();
    select();
    p.onContext(target, e.clientX, e.clientY);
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
      <div className="tl-inner" style={{ width: widthPx + HEAD_W }} {...emptyScrub}>
        <div className="tl-row">
          <div className="tl-head tl-corner" />
          <div
            className="tl-ruler"
            style={{ width: widthPx }}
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
        </div>

        <div className="tl-row tl-row-main">
          <LaneHead kind="main" name="Mạch chính">
            <MainTrackControls
              clips={p.placed.map((pc) => pc.clip)}
              run={p.run}
              orderLocked={p.orderLocked}
              onToggleOrderLock={p.onToggleOrderLock}
            />
          </LaneHead>
          <div className="tl-track" style={{ width: widthPx }} {...dropHandlers({ kind: "main" })} {...emptyScrub}>
            {shown.map((pc) => {
              const asset = p.assets.get(pc.clip.asset_id);
              const classes = ["tl-clip"];
              if (pc.clip.id === p.selectedId || p.selectedIds.has(pc.clip.id)) classes.push("selected");
              if (dropIndex === pc.index && dragId && dragId !== pc.clip.id) classes.push("drop-target");
              const tr = pc.clip.transition_in;
              return (
                <Fragment key={pc.clip.id}>
                  <div
                    className={classes.join(" ")}
                    style={{
                      left: pc.start * pxPerMs,
                      width: Math.max((pc.end - pc.start) * pxPerMs, 2),
                      background: assetColor(pc.clip.asset_id),
                    }}
                    title={`${asset?.original_name ?? pc.clip.asset_id}\nnguồn ${formatMs(pc.clip.in_ms)} → ${formatMs(pc.clip.out_ms)}\n${p.orderLocked ? "thứ tự đang khoá (ổ khoá ở đầu làn)" : "kéo thả để đổi thứ tự"}`}
                    draggable={!trim && !p.orderLocked}
                    onDragStart={(e) => {
                      if (trim) return e.preventDefault();
                      setDragId(pc.clip.id);
                      e.dataTransfer.effectAllowed = "move";
                      e.dataTransfer.setData("text/plain", pc.clip.id);
                    }}
                    onDragOver={(e) => {
                      if (isAssetDrag([...e.dataTransfer.types])) return; // a library file: the track handles it
                      e.preventDefault();
                      setDropIndex(pc.index);
                    }}
                    onDragLeave={() => setDropIndex((d) => (d === pc.index ? null : d))}
                    onDrop={(e) => {
                      if (isAssetDrag([...e.dataTransfer.types])) return;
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
                      const mod = e.ctrlKey || e.metaKey ? "toggle" : e.shiftKey ? "range" : undefined;
                      p.onSelect(pc.clip.id, mod);
                      if (!mod) p.onSeek(msAtEvent(e));
                    }}
                    onContextMenu={context({ kind: "clip", id: pc.clip.id }, () => p.onSelect(pc.clip.id))}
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
                  {tr && (
                    <button
                      type="button"
                      className="tl-trans"
                      style={{ left: pc.start * pxPerMs, width: Math.max(tr.duration_ms * pxPerMs, 10) }}
                      title={`Chuyển cảnh: ${TRANSITION_LABEL[tr.kind as TransitionKind] ?? tr.kind}, ${tr.duration_ms / 1000} s (bấm để sửa ở khung thuộc tính)`}
                      aria-label={`Chuyển cảnh ${TRANSITION_LABEL[tr.kind as TransitionKind] ?? tr.kind} vào clip ${pc.index + 1}`}
                      onClick={(e) => {
                        e.stopPropagation();
                        p.onSelect(pc.clip.id);
                      }}
                    >
                      ⟩⟨
                    </button>
                  )}
                </Fragment>
              );
            })}
          </div>
        </div>

        {p.tracks.map((track, n) => (
          <div key={track.id} className="tl-row">
            <TrackHeader track={track} index={n} run={p.run} />
            <div
              className={`tl-lane ${track.kind}${track.muted && track.kind === "audio" ? " muted" : ""}`}
              style={{ width: widthPx }}
              {...emptyScrub}
              {...dropHandlers({ kind: "track", trackId: track.id })}
            >
              {(track.items ?? []).map((item) => {
                const dragging = itemDrag?.itemId === item.id;
                const base = p.startOf(item);
                const ref = p.assets.get(item.asset_id)?.ref;
                const trimOf = (side: EdgeSide, d: number) =>
                  trimItemEdge(item, base, side, d, ref?.duration_ms ?? item.out_ms, p.minClipMs, !!ref?.still);
                const ed = edgeDelta(item.id);
                const live = ed ? trimOf(ed.side, ed.deltaMs) : null;
                const start = live ? live.start : dragging ? Math.max(0, base + itemDrag.deltaMs) : base;
                const len = live ? live.out_ms - live.in_ms : item.out_ms - item.in_ms;
                const before = { start: base, in_ms: item.in_ms, out_ms: item.out_ms };
                return (
                  <div
                    key={item.id}
                    className={`tl-item${item.transform ? " overlay" : ""}${item.id === p.selectedItemId ? " selected" : ""}`}
                    onContextMenu={context({ kind: "item", id: item.id }, () => p.onSelectItem(item.id))}
                    style={{ left: start * pxPerMs, width: Math.max(len * pxPerMs, 4) }}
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
                    {edgeHandle("item", item.id, "start", (d) => p.onTrimItem(item.id, before, trimOf("start", d)))}
                    {p.assets.get(item.asset_id)?.original_name ?? item.asset_id}
                    {edgeHandle("item", item.id, "end", (d) => p.onTrimItem(item.id, before, trimOf("end", d)))}
                  </div>
                );
              })}
            </div>
          </div>
        ))}

        {p.captions.length > 0 && (
          <div className="tl-row">
            <LaneHead kind="caption" name="Phụ đề">
              <IconButton
                icon={p.captionsMuted ? <EyeOff size={14} /> : <Eye size={14} />}
                label={
                  p.captionsMuted
                    ? "Phụ đề đang không in vào video — bấm để in"
                    : "Phụ đề đang in vào video — bấm để không in"
                }
                active={p.captionsMuted}
                onClick={() => void p.run([{ op: "set_caption_track", muted: !p.captionsMuted }])}
              />
            </LaneHead>
            <div
              className={`tl-lane caption${p.captionsMuted ? " muted" : ""}`}
              style={{ width: widthPx }}
              {...emptyScrub}
            >
              {p.captions.map((c) => {
                const dragging = capDrag?.itemId === c.caption.id;
                const ed = edgeDelta(c.caption.id);
                const span = { start: c.start, duration: c.caption.duration_ms };
                const live = ed ? trimSpanEdge(c.start, c.caption.duration_ms, "end", ed.deltaMs, p.minClipMs) : null;
                const start = dragging ? Math.max(0, c.start + capDrag.deltaMs) : c.start;
                const shownEnd = live ? start + live.duration : c.end;
                return (
                  <div
                    key={c.caption.id}
                    className={`tl-item caption${c.caption.id === p.selectedCaptionId ? " selected" : ""}`}
                    onContextMenu={context({ kind: "caption", id: c.caption.id }, () =>
                      p.onSelectCaption(c.caption.id),
                    )}
                    style={{ left: start * pxPerMs, width: Math.max((shownEnd - start) * pxPerMs, 3) }}
                    title={`${c.caption.text}\ngắn vào clip — đi theo khi cắt · kéo để dời, kéo mép phải để đổi độ dài`}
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
                    {edgeHandle("caption", c.caption.id, "end", (d) =>
                      p.onTrimSpan(
                        "caption",
                        c.caption.id,
                        span,
                        trimSpanEdge(c.start, c.caption.duration_ms, "end", d, p.minClipMs),
                      ),
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {p.titles.length > 0 && (
          <div className="tl-row">
            <LaneHead kind="text" name="Chữ" />
            <div className="tl-lane titles" style={{ width: widthPx }} {...emptyScrub}>
              {p.titles.map((t) => {
                const dragging = titleDrag?.itemId === t.title.id;
                const ed = edgeDelta(t.title.id);
                const span = { start: t.start, duration: t.title.duration_ms };
                const live = ed ? trimSpanEdge(t.start, t.title.duration_ms, ed.side, ed.deltaMs, p.minClipMs) : null;
                const start = live ? live.start : dragging ? Math.max(0, t.start + titleDrag.deltaMs) : t.start;
                const width = live ? live.duration : t.end - t.start;
                return (
                  <div
                    key={t.title.id}
                    className={`tl-item title${t.title.id === p.selectedTitleId ? " selected" : ""}`}
                    onContextMenu={context({ kind: "title", id: t.title.id }, () => p.onSelectTitle(t.title.id))}
                    style={{ left: start * pxPerMs, width: Math.max(width * pxPerMs, 3) }}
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
                    {edgeHandle("title", t.title.id, "start", (d) =>
                      p.onTrimSpan(
                        "title",
                        t.title.id,
                        span,
                        trimSpanEdge(t.start, t.title.duration_ms, "start", d, p.minClipMs),
                      ),
                    )}
                    {t.title.text}
                    {edgeHandle("title", t.title.id, "end", (d) =>
                      p.onTrimSpan(
                        "title",
                        t.title.id,
                        span,
                        trimSpanEdge(t.start, t.title.duration_ms, "end", d, p.minClipMs),
                      ),
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {markLo !== null && markHi !== null && (
          <div className="tl-mark" style={{ left: HEAD_W + markLo * pxPerMs, width: (markHi - markLo) * pxPerMs }} />
        )}
        {p.previewCuts.map((r) => (
          <div
            key={`p${r.start_ms}`}
            className="tl-cut-preview"
            style={{ left: HEAD_W + r.start_ms * pxPerMs, width: (r.end_ms - r.start_ms) * pxPerMs }}
          />
        ))}
        <div className="tl-playhead" style={{ left: HEAD_W + p.playheadMs * pxPerMs }} />
        {drop && <div className="tl-drop-line" style={{ left: HEAD_W + drop.ms * pxPerMs }} />}
      </div>
    </div>
  );
}
