/**
 * Minimal preview engine: one <video> element plays the main track clip by clip
 * from asset proxies. Proxy time == source time (backend keeps timestamps), so a
 * clip is played by seeking the proxy to `in_ms` and stopping at `out_ms`.
 *
 * Small hiccups at clip boundaries are acceptable in phase 1; the render is exact.
 */

import { clamp, clipAt, type PlacedClip } from "./timeline-math";

export type PreviewCallbacks = {
  onTime: (ms: number) => void;
  onPlayingChange: (playing: boolean) => void;
};

const BOUNDARY_SLACK_MS = 20;

export class PreviewPlayer {
  private placed: PlacedClip[] = [];
  private current: PlacedClip | undefined;
  private loadedSrc = "";
  private raf = 0;
  private playing = false;
  private timeMs = 0;

  constructor(
    private readonly video: HTMLVideoElement,
    private readonly srcFor: (assetId: string) => string,
    private readonly cb: PreviewCallbacks,
  ) {}

  get duration(): number {
    return this.placed.length ? this.placed[this.placed.length - 1].end : 0;
  }

  get isPlaying(): boolean {
    return this.playing;
  }

  setClips(placed: PlacedClip[]): void {
    this.placed = placed;
    // keep the playhead where it was (clamped), reload the clip under it
    void this.seek(Math.min(this.timeMs, this.duration), false);
  }

  async seek(ms: number, resumePlayback = this.playing): Promise<void> {
    this.timeMs = clamp(ms, 0, this.duration);
    this.cb.onTime(this.timeMs);
    const p = clipAt(this.placed, this.timeMs) ?? this.placed[this.placed.length - 1];
    if (!p) {
      this.current = undefined;
      this.stop();
      this.video.removeAttribute("src");
      this.loadedSrc = "";
      this.video.load();
      return;
    }
    this.current = p;
    const offset = clamp(this.timeMs - p.start, 0, p.end - p.start);
    await this.load(p.clip.asset_id);
    this.video.currentTime = (p.clip.in_ms + offset) / 1000;
    if (resumePlayback && this.timeMs < this.duration) await this.startVideo();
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
    this.stop();
  }

  private async load(assetId: string): Promise<void> {
    const src = this.srcFor(assetId);
    if (src === this.loadedSrc) return;
    this.loadedSrc = src;
    this.video.src = src;
    await new Promise<void>((resolve) => {
      const done = () => {
        this.video.removeEventListener("loadedmetadata", done);
        this.video.removeEventListener("error", done);
        resolve();
      };
      this.video.addEventListener("loadedmetadata", done);
      this.video.addEventListener("error", done);
    });
  }

  private async startVideo(): Promise<void> {
    try {
      await this.video.play();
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
    this.video.pause();
    if (this.playing) {
      this.playing = false;
      this.cb.onPlayingChange(false);
    }
  }

  private tick = (): void => {
    const p = this.current;
    if (!this.playing || !p) return;
    const srcMs = this.video.currentTime * 1000;
    const tl = p.start + (srcMs - p.clip.in_ms);
    if (srcMs >= p.clip.out_ms - BOUNDARY_SLACK_MS || this.video.ended) {
      const next = this.placed[p.index + 1];
      if (!next) {
        this.stop();
        this.timeMs = this.duration;
        this.cb.onTime(this.timeMs);
        return;
      }
      void this.seek(next.start, true);
      return;
    }
    this.timeMs = clamp(tl, p.start, p.end);
    this.cb.onTime(this.timeMs);
    this.raf = requestAnimationFrame(this.tick);
  };
}
