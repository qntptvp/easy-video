"use client";

import { Ellipsis, Lock, LockOpen, Volume2, VolumeX } from "lucide-react";

import type { Operation, Schemas } from "@/lib/api";
import { allClipsVolume, commonVolume, type VolumeClip } from "@/lib/clip-volume";

import Field from "@/components/ui/Field";
import IconButton from "@/components/ui/IconButton";
import Menu, { MenuItem } from "@/components/ui/Menu";
import VolumeField, { MUTE_DB } from "@/components/ui/VolumeField";

type Track = Schemas["Track"];

export type LaneKind = "main" | "broll" | "music" | "caption" | "text";

/** The header at the left of a timeline lane: kind colour, name and the lane's own controls. */
export function LaneHead({ kind, name, children }: { kind: LaneKind; name: string; children?: React.ReactNode }) {
  return (
    <div className={`tl-head kind-${kind}`}>
      <span className="tl-head-name" title={name}>
        {name}
      </span>
      {children}
    </div>
  );
}

/** Controls of the main track: lock the clip order, sound of all clips (e.g. under a narration). */
export function MainTrackControls({
  clips,
  run,
  orderLocked,
  onToggleOrderLock,
}: {
  clips: VolumeClip[];
  run: (ops: Operation[]) => Promise<boolean>;
  orderLocked: boolean;
  onToggleOrderLock: () => void;
}) {
  const common = commonVolume(clips);
  const muted = clips.length > 0 && clips.every((c) => (c.volume_db ?? 0) <= MUTE_DB);
  const setAll = (db: number) => {
    const ops = allClipsVolume(clips, db);
    if (ops.length) void run(ops);
  };
  return (
    <>
      <IconButton
        icon={orderLocked ? <Lock size={14} /> : <LockOpen size={14} />}
        label={
          orderLocked
            ? "Thứ tự clip đang khoá (không kéo nhầm được). Bấm để cho kéo thả đổi thứ tự"
            : "Khoá thứ tự clip, để kéo nhầm không đổi chỗ clip"
        }
        active={orderLocked}
        onClick={onToggleOrderLock}
      />
      <IconButton
        icon={muted ? <VolumeX size={14} /> : <Volume2 size={14} />}
        label={muted ? "Bật lại tiếng mọi clip (về 0 dB)" : "Tắt tiếng mọi clip ở mạch chính"}
        active={muted}
        disabled={!clips.length}
        onClick={() => setAll(muted ? 0 : MUTE_DB)}
      />
      <Menu label="Âm lượng mạch chính" trigger={<Ellipsis size={14} aria-hidden="true" />} align="start">
        <div className="menu-form">
          <strong>Mạch chính</strong>
          <VolumeField
            label="Âm lượng mọi clip"
            value={common ?? 0}
            disabled={!clips.length}
            hint="Đặt cùng một mức cho mọi clip (ví dụ nhỏ tiếng gốc khi có lời đọc). Mỗi clip vẫn chỉnh riêng được ở khung phải"
            onCommit={setAll}
          />
          {common === null && <span className="muted">Các clip đang có mức khác nhau.</span>}
        </div>
      </Menu>
    </>
  );
}

/** Header of an added track (b-roll / overlay video track, or music track). */
export function TrackHeader({
  track,
  index,
  run,
}: {
  track: Track;
  index: number;
  run: (ops: Operation[]) => Promise<boolean>;
}) {
  const audio = track.kind === "audio";
  const name = track.name || (audio ? `Nhạc ${index + 1}` : `Video ${index + 1}`);
  const set = (patch: Partial<Extract<Operation, { op: "set_track" }>>) =>
    void run([{ op: "set_track", track_id: track.id, ducking_off: false, ...patch }]);

  return (
    <LaneHead kind={audio ? "music" : "broll"} name={name}>
      <IconButton
        icon={track.muted ? <VolumeX size={14} /> : <Volume2 size={14} />}
        label={track.muted ? `Bật tiếng ${name}` : `Tắt tiếng ${name}`}
        active={!!track.muted}
        onClick={() => set({ muted: !track.muted })}
      />
      <Menu label={`Thiết lập ${name}`} trigger={<Ellipsis size={14} aria-hidden="true" />} align="start">
        {(close) => (
          <div className="menu-form">
            <strong>{name}</strong>
            <VolumeField label="Âm lượng" value={track.volume_db ?? 0} onCommit={(v) => set({ volume_db: v })} />
            {audio && (
              <label className="row" title="Tự hạ nhạc khi có lời nói ở mạch chính (dùng kết quả phân tích lời nói)">
                <input
                  type="checkbox"
                  checked={!!track.ducking}
                  onChange={(e) =>
                    void run([
                      e.target.checked
                        ? {
                            op: "set_track",
                            track_id: track.id,
                            ducking_off: false,
                            ducking: { under_speech_db: -12, fade_ms: 300 },
                          }
                        : { op: "set_track", track_id: track.id, ducking_off: true },
                    ])
                  }
                />
                Hạ nhạc khi có lời nói
              </label>
            )}
            {audio && track.ducking && (
              <Field
                label="Hạ xuống"
                unit="dB"
                value={track.ducking.under_speech_db ?? -12}
                min={-60}
                max={0}
                decimals={1}
                onCommit={(v) => set({ ducking: { under_speech_db: v, fade_ms: track.ducking?.fade_ms ?? 300 } })}
              />
            )}
            <MenuItem danger close={close} onSelect={() => void run([{ op: "remove_track", track_id: track.id }])}>
              Xoá track
            </MenuItem>
          </div>
        )}
      </Menu>
    </LaneHead>
  );
}
