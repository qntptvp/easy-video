/**
 * Preview of audio tracks: one <audio> element per item, kept in sync with the
 * main preview clock. Volumes follow the same maths as the render (item/track dB,
 * fades, ducking). Preview may be a few tens of ms off; the render is exact.
 */

import type { Schemas } from "./api";
import { clamp, dbToGain, duckGain, duckIntervals, fadeGain, type Interval } from "./timeline-math";

type Track = Schemas["Track"];
type Item = Schemas["TrackItem"];

const RESYNC_MS = 150;

export class AudioTracksPlayer {
  private els = new Map<string, HTMLAudioElement>();

  constructor(private readonly srcFor: (assetId: string) => string) {}

  /** Call on every clock update and whenever tracks or play state change. */
  sync(
    tMs: number,
    playing: boolean,
    tracks: readonly Track[],
    speech: readonly Interval[],
    startOf: (item: Item) => number,
  ): void {
    const alive = new Set<string>();
    for (const track of tracks) {
      if (track.kind === "video") continue; // b-roll sound comes from the b-roll video element
      const held = track.ducking ? duckIntervals(speech, track.ducking.fade_ms ?? 300) : [];
      for (const item of track.items ?? []) {
        alive.add(item.id);
        const dur = item.out_ms - item.in_ms;
        const offset = tMs - startOf(item);
        const el = this.element(item.id, this.srcFor(item.asset_id));
        if (track.muted || offset < 0 || offset >= dur) {
          if (!el.paused) el.pause();
          continue;
        }
        let gain = dbToGain((item.volume_db ?? 0) + (track.volume_db ?? 0));
        gain *= fadeGain(offset, dur, item.fade_in_ms ?? 0, item.fade_out_ms ?? 0);
        if (track.ducking && held.length) {
          gain *= duckGain(tMs, held, track.ducking.under_speech_db ?? -10, track.ducking.fade_ms ?? 300);
        }
        el.volume = clamp(gain, 0, 1); // HTML audio cannot amplify; render can
        const want = (item.in_ms + offset) / 1000;
        if (!playing) {
          if (!el.paused) el.pause();
          continue;
        }
        if (el.paused || Math.abs(el.currentTime - want) * 1000 > RESYNC_MS) {
          el.currentTime = want;
          el.play().catch(() => undefined);
        }
      }
    }
    for (const [id, el] of this.els) {
      if (!alive.has(id)) {
        el.pause();
        el.removeAttribute("src");
        this.els.delete(id);
      }
    }
  }

  destroy(): void {
    for (const el of this.els.values()) el.pause();
    this.els.clear();
  }

  private element(id: string, src: string): HTMLAudioElement {
    let el = this.els.get(id);
    if (!el) {
      el = new Audio();
      el.preload = "auto";
      this.els.set(id, el);
    }
    if (el.dataset.src !== src) {
      el.dataset.src = src;
      el.src = src;
    }
    return el;
  }
}
