/**
 * Preview of b-roll cutaways: one <video> element stacked above the main preview.
 * It shows the item under the playhead (the last video track wins, like in render)
 * and is hidden otherwise. Its sound follows the track's mute/volume settings.
 */

import type { Schemas } from "./api";
import { clamp, dbToGain } from "./timeline-math";

type Track = Schemas["Track"];
type Item = Schemas["TrackItem"];

const RESYNC_MS = 150;

export class BrollPlayer {
  private src = "";

  constructor(
    private readonly el: HTMLVideoElement,
    private readonly srcFor: (assetId: string) => string,
  ) {
    this.el.style.visibility = "hidden";
  }

  sync(tMs: number, playing: boolean, tracks: readonly Track[], startOf: (item: Item) => number): void {
    let active: { track: Track; item: Item; offset: number } | undefined;
    for (const track of tracks) {
      if (track.kind !== "video") continue;
      for (const item of track.items ?? []) {
        const offset = tMs - startOf(item);
        if (offset >= 0 && offset < item.out_ms - item.in_ms) active = { track, item, offset };
      }
    }
    const el = this.el;
    if (!active) {
      el.style.visibility = "hidden";
      if (!el.paused) el.pause();
      return;
    }
    const src = this.srcFor(active.item.asset_id);
    if (this.src !== src) {
      this.src = src;
      el.src = src;
    }
    el.style.visibility = "visible";
    el.muted = !!active.track.muted;
    el.volume = clamp(dbToGain((active.item.volume_db ?? 0) + (active.track.volume_db ?? 0)), 0, 1);
    const want = (active.item.in_ms + active.offset) / 1000;
    if (!playing) {
      if (!el.paused) el.pause();
      if (Math.abs(el.currentTime - want) > 0.03) el.currentTime = want; // scrubbing shows the right frame
      return;
    }
    if (el.paused || Math.abs(el.currentTime - want) * 1000 > RESYNC_MS) {
      el.currentTime = want;
      el.play().catch(() => undefined);
    }
  }

  destroy(): void {
    this.el.pause();
  }
}
