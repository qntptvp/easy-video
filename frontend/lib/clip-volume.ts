import type { Operation } from "./api";

/** What these helpers need of a main-track clip. */
export type VolumeClip = { id: string; volume_db?: number | null };

/** The main track's volume if every clip has the same one, else null (mixed). */
export function commonVolume(clips: VolumeClip[]): number | null {
  if (!clips.length) return null;
  const v = clips[0].volume_db ?? 0;
  return clips.every((c) => (c.volume_db ?? 0) === v) ? v : null;
}

/** Ops that give every clip `db` (clips already there are left out): one undoable version. */
export function allClipsVolume(clips: VolumeClip[], db: number): Operation[] {
  return clips
    .filter((c) => (c.volume_db ?? 0) !== db)
    .map((c) => ({ op: "set_clip_volume", clip_id: c.id, volume_db: db }) as Operation);
}
