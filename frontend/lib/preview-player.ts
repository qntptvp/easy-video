/**
 * Preview engine: two stacked <video> elements play the main track clip by clip
 * from asset proxies. Proxy time == source time (the backend keeps timestamps), so
 * a clip plays by seeking the proxy to `in_ms` and stopping at `out_ms`.
 *
 * While one element plays, the other is loaded and pre-seeked to the next clip's
 * start, so crossing a clip boundary is just a visibility swap (no seek wait).
 * If the next clip is not ready in time it falls back to a normal seek.
 * The render is always exact; this is only the preview.
 */

import { clamp, clipAt, dbToGain, type PlacedClip } from "./timeline-math";

export type PreviewCallbacks = {
  onTime: (ms: number) => void;
  onPlayingChange: (playing: boolean) => void;
};

const BOUNDARY_SLACK_MS = 20;

type Slot = {
  el: HTMLVideoElement;
  src: string;
  /** clip index this element is positioned for (-1: none) */
  preparedFor: number;
};

function waitFor(el: HTMLVideoElement, event: "loadedmetadata" | "seeked"): Promise<void> {
  return new Promise((resolve) => {
    const done = () => {
      el.removeEventListener(event, done);
      el.removeEventListener("error", done);
      resolve();
    };
    el.addEventListener(event, done);
    el.addEventListener("error", done);
  });
}

export class PreviewPlayer {
  private placed: PlacedClip[] = [];
  private current: PlacedClip | undefined;
  private slots: [Slot, Slot];
  private active = 0;
  private raf = 0;
  private playing = false;
  private timeMs = 0;
  private generation = 0; // bumps on every seek/timeline change; stale async work bails out

  constructor(
    videos: [HTMLVideoElement, HTMLVideoElement],
    private readonly srcFor: (assetId: string) => string,
    private readonly cb: PreviewCallbacks,
  ) {
    this.slots = [
      { el: videos[0], src: "", preparedFor: -1 },
      { el: videos[1], src: "", preparedFor: -1 },
    ];
    this.show(0);
  }

  get duration(): number {
    return this.placed.length ? this.placed[this.placed.length - 1].end : 0;
  }

  get isPlaying(): boolean {
    return this.playing;
  }

  setClips(placed: PlacedClip[]): void {
    this.placed = placed;
    for (const s of this.slots) s.preparedFor = -1;
    // keep the playhead where it was (clamped), reload the clip under it
    void this.seek(Math.min(this.timeMs, this.duration), false);
  }

  async seek(ms: number, resumePlayback = this.playing): Promise<void> {
    const gen = ++this.generation;
    cancelAnimationFrame(this.raf);
    this.timeMs = clamp(ms, 0, this.duration);
    this.cb.onTime(this.timeMs);
    const p = clipAt(this.placed, this.timeMs) ?? this.placed[this.placed.length - 1];
    if (!p) {
      this.current = undefined;
      this.stop();
      for (const s of this.slots) this.unload(s);
      return;
    }
    this.current = p;
    const slot = this.slots[this.active];
    this.slots[1 - this.active].el.pause();
    const offset = clamp(this.timeMs - p.start, 0, p.end - p.start);
    await this.position(slot, p, offset);
    if (gen !== this.generation) return;
    if (resumePlayback && this.timeMs < this.duration) await this.startVideo();
    else if (!resumePlayback) this.stop();
    void this.prepareNext(gen);
  }

  async play(): Promise<void> {
    if (!this.placed.length) return;
    if (this.timeMs >= this.duration - BOUNDARY_SLACK_MS) await this.seek(0, false);
    await this.startVideo();
  }

  pause(): void {
    this.stop();
  }

  toggle(): void {
    if (this.playing) this.pause();
    else void this.play();
  }

  destroy(): void {
    this.generation++;
    this.stop();
  }

  // ------------------------------------------------------------ internals

  private show(index: number): void {
    this.slots.forEach((s, i) => {
      s.el.style.visibility = i === index ? "visible" : "hidden";
      s.el.muted = i !== index;
    });
  }

  private unload(s: Slot): void {
    s.el.pause();
    s.el.removeAttribute("src");
    s.el.load();
    s.src = "";
    s.preparedFor = -1;
  }

  /** Load the clip's proxy into `slot` and seek to `offset` ms inside the clip. */
  private async position(slot: Slot, p: PlacedClip, offset: number): Promise<void> {
    slot.el.volume = clamp(dbToGain(p.clip.volume_db ?? 0), 0, 1); // HTML media cannot amplify
    const src = this.srcFor(p.clip.asset_id);
    if (slot.src !== src) {
      slot.src = src;
      slot.el.src = src;
      await waitFor(slot.el, "loadedmetadata");
    }
    const target = (p.clip.in_ms + offset) / 1000;
    if (Math.abs(slot.el.currentTime - target) > 0.001) {
      const seeked = waitFor(slot.el, "seeked");
      slot.el.currentTime = target;
      await seeked;
    }
    slot.preparedFor = offset === 0 ? p.index : -1;
  }

  /** Pre-load and pre-seek the next clip on the hidden element. */
  private async prepareNext(gen: number): Promise<void> {
    const cur = this.current;
    const next = cur && this.placed[cur.index + 1];
    if (!next) return;
    const standby = this.slots[1 - this.active];
    if (standby.preparedFor === next.index) return;
    standby.preparedFor = -1;
    standby.el.pause();
    await this.position(standby, next, 0);
    if (gen !== this.generation) standby.preparedFor = -1;
  }

  private async startVideo(): Promise<void> {
    try {
      await this.slots[this.active].el.play();
    } catch {
      return; // e.g. autoplay blocked or source missing
    }
    if (!this.playing) {
      this.playing = true;
      this.cb.onPlayingChange(true);
    }
    cancelAnimationFrame(this.raf);
    this.raf = requestAnimationFrame(this.tick);
  }

  private stop(): void {
    cancelAnimationFrame(this.raf);
    for (const s of this.slots) s.el.pause();
    if (this.playing) {
      this.playing = false;
      this.cb.onPlayingChange(false);
    }
  }

  private tick = (): void => {
    const p = this.current;
    if (!this.playing || !p) return;
    const el = this.slots[this.active].el;
    const srcMs = el.currentTime * 1000;
    if (srcMs >= p.clip.out_ms - BOUNDARY_SLACK_MS || el.ended) {
      const next = this.placed[p.index + 1];
      if (!next) {
        this.stop();
        this.timeMs = this.duration;
        this.cb.onTime(this.timeMs);
        return;
      }
      const standby = this.slots[1 - this.active];
      if (standby.preparedFor === next.index) {
        // gapless path: swap elements
        el.pause();
        this.active = 1 - this.active;
        this.show(this.active);
        this.current = next;
        this.timeMs = next.start;
        this.cb.onTime(this.timeMs);
        standby.el.play().catch(() => undefined);
        this.slots[1 - this.active].preparedFor = -1;
        void this.prepareNext(this.generation);
        this.raf = requestAnimationFrame(this.tick);
      } else {
        void this.seek(next.start, true); // next clip not ready yet: plain seek
      }
      return;
    }
    this.timeMs = clamp(p.start + (srcMs - p.clip.in_ms), p.start, p.end);
    this.cb.onTime(this.timeMs);
    this.raf = requestAnimationFrame(this.tick);
  };
}
