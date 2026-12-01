"use client";

import { animState, REACH } from "@/lib/animations";

import { useEffect, useRef } from "react";

import FreeElement from "./FreeElement";

import type { Schemas } from "@/lib/api";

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
  onContext?: (itemId: string, x: number, y: number) => void;
  onTransform: (itemId: string, t: Transform) => void;
};

const r3 = (v: number) => Math.round(v * 1000) / 1000;

/**
 * Overlays (video-track items with a transform) on the preview frame, stacked in track order
 * like the render. Each is a free element: move, resize, rotate; one operation per release.
 */
export default function OverlayLayer(p: Props) {
  const active: { track: Track; item: Item; offset: number }[] = [];
  for (const track of p.tracks) {
    if (track.kind !== "video") continue;
    for (const item of track.items ?? []) {
      const offset = p.playheadMs - p.startOf(item);
      if (item.transform && offset >= 0 && offset < item.out_ms - item.in_ms) active.push({ track, item, offset });
    }
  }
  return (
    <div className="overlay-layer">
      {active.map(({ track, item, offset }) => {
        const t = item.transform as Transform;
        const anim = animState(item, offset, item.out_ms - item.in_ms, REACH.overlay);
        const aspect = p.aspectOf(item.asset_id) || 16 / 9;
        const scale = t.scale ?? 0.3;
        return (
          <FreeElement
            key={item.id}
            x={(t.x ?? 0.5) + anim.dx}
            y={(t.y ?? 0.5) + anim.dy}
            rotation={t.rotation ?? 0}
            flipH={!!t.flip_h}
            flipV={!!t.flip_v}
            opacity={(t.opacity ?? 1) * anim.alpha}
            width={`${scale * 100}%`}
            height={`${((scale * p.outputAspect) / aspect) * 100}%`}
            className="overlay-item"
            selected={item.id === p.selectedItemId}
            onSelect={() => p.onSelect(item.id)}
            onContextMenu={(e) => p.onContext?.(item.id, e.clientX, e.clientY)}
            onCommit={(c) =>
              p.onTransform(item.id, {
                ...t,
                x: c.x,
                y: c.y,
                rotation: c.rotation,
                scale: r3(Math.min(3, Math.max(0.02, scale * c.factor))),
              })
            }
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
          </FreeElement>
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
