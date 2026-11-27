"use client";

import { useEffect, useRef, useState } from "react";

import type { Schemas } from "@/lib/api";
import { clamp } from "@/lib/timeline-math";

type Track = Schemas["Track"];
type Item = Schemas["TrackItem"];
type Transform = NonNullable<Item["transform"]>;

type Props = {
  tracks: Track[];
  playheadMs: number;
  playing: boolean;
  startOf: (item: Item) => number;
  isStill: (assetId: string) => boolean;
  /** natural width / height of an asset's picture (for the overlay box height) */
  aspectOf: (assetId: string) => number;
  srcFor: (assetId: string) => string;
  outputAspect: number; // output width / height
  selectedItemId: string | null;
  onSelect: (itemId: string) => void;
  onTransform: (itemId: string, t: Transform) => void;
};

type Drag = { itemId: string; mode: "move" | "resize"; x0: number; y0: number; base: Transform; cur: Transform };

/**
 * Overlays (video-track items with a transform) on top of the preview frame, stacked in track
 * order like the render. Drag to move, drag the corner to resize; one operation on release.
 */
export default function OverlayLayer(p: Props) {
  const ref = useRef<HTMLDivElement>(null);
  const [drag, setDrag] = useState<Drag | null>(null);

  const active: { track: Track; item: Item; offset: number }[] = [];
  for (const track of p.tracks) {
    if (track.kind !== "video") continue;
    for (const item of track.items ?? []) {
      const offset = p.playheadMs - p.startOf(item);
      if (item.transform && offset >= 0 && offset < item.out_ms - item.in_ms) active.push({ track, item, offset });
    }
  }

  const frac = (e: React.PointerEvent) => {
    const r = ref.current?.getBoundingClientRect();
    return r ? { fx: (e.clientX - (drag?.x0 ?? 0)) / r.width, fy: (e.clientY - (drag?.y0 ?? 0)) / r.height } : null;
  };

  return (
    <div ref={ref} className="overlay-layer">
      {active.map(({ track, item, offset }) => {
        const t = drag?.itemId === item.id ? drag.cur : (item.transform as Transform);
        const aspect = p.aspectOf(item.asset_id) || 16 / 9;
        const wPct = t.scale * 100;
        const hPct = ((t.scale * p.outputAspect) / aspect) * 100; // height as % of the frame height
        const selected = item.id === p.selectedItemId;
        return (
          <div
            key={item.id}
            className={`overlay-item${selected ? " selected" : ""}`}
            style={{
              left: `${t.x * 100 - wPct / 2}%`,
              top: `${t.y * 100 - hPct / 2}%`,
              width: `${wPct}%`,
              height: `${hPct}%`,
              opacity: t.opacity ?? 1,
            }}
            title="Kéo để dời · kéo góc dưới phải để đổi cỡ"
            onClick={(e) => e.stopPropagation()}
            onPointerDown={(e) => {
              e.stopPropagation();
              try {
                (e.target as Element).setPointerCapture(e.pointerId);
              } catch {
                // some pointers cannot be captured; dragging still works over the overlay
              }
              p.onSelect(item.id);
              const mode = (e.target as HTMLElement).dataset.handle ? "resize" : "move";
              const base = item.transform as Transform;
              setDrag({ itemId: item.id, mode, x0: e.clientX, y0: e.clientY, base, cur: base });
            }}
            onPointerMove={(e) => {
              if (drag?.itemId !== item.id) return;
              const d = frac(e);
              if (!d) return;
              const b = drag.base;
              const cur =
                drag.mode === "move"
                  ? { ...b, x: clamp(b.x + d.fx, 0, 1), y: clamp(b.y + d.fy, 0, 1) }
                  : { ...b, scale: clamp(b.scale + d.fx * 2, 0.02, 1) }; // the box grows on both sides
              setDrag({ ...drag, cur });
            }}
            onPointerUp={() => {
              if (drag?.itemId !== item.id) return;
              const { cur, base } = drag;
              setDrag(null);
              const round = (v: number) => Math.round(v * 1000) / 1000;
              const next = { ...cur, x: round(cur.x), y: round(cur.y), scale: round(cur.scale) };
              if (next.x !== base.x || next.y !== base.y || next.scale !== base.scale) p.onTransform(item.id, next);
            }}
          >
            {p.isStill(item.asset_id) ? (
              // eslint-disable-next-line @next/next/no-img-element -- a local proxy, not a page image
              <img src={p.srcFor(item.asset_id)} alt="" draggable={false} />
            ) : (
              <OverlayVideo
                src={p.srcFor(item.asset_id)}
                timeS={(item.in_ms + offset) / 1000}
                playing={p.playing}
                muted={!!track.muted}
              />
            )}
            {selected && <span className="overlay-handle" data-handle="resize" />}
          </div>
        );
      })}
    </div>
  );
}

/** A picture-in-picture video kept in step with the preview clock. */
function OverlayVideo({
  src,
  timeS,
  playing,
  muted,
}: {
  src: string;
  timeS: number;
  playing: boolean;
  muted: boolean;
}) {
  const ref = useRef<HTMLVideoElement>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.muted = muted;
    if (!playing) {
      if (!el.paused) el.pause();
      if (Math.abs(el.currentTime - timeS) > 0.03) el.currentTime = timeS;
    } else if (el.paused || Math.abs(el.currentTime - timeS) > 0.15) {
      el.currentTime = timeS;
      el.play().catch(() => undefined);
    }
  }, [timeS, playing, muted]);
  return <video ref={ref} src={src} playsInline preload="auto" />;
}
