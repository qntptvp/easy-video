"use client";

import { Ellipsis, Volume2, VolumeX } from "lucide-react";

import type { Operation, Schemas } from "@/lib/api";

import Field from "@/components/ui/Field";
import IconButton from "@/components/ui/IconButton";
import Menu, { MenuItem } from "@/components/ui/Menu";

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
            <Field
              label="Âm lượng"
              unit="dB"
              value={track.volume_db ?? 0}
              min={-60}
              max={12}
              step={0.5}
              decimals={1}
              hint="0 = giữ nguyên, −6 ≈ nhỏ một nửa. Kéo nhãn hoặc dùng phím ↑↓"
              onCommit={(v) => set({ volume_db: v })}
            />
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
