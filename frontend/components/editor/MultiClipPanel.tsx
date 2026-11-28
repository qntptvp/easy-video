"use client";

import { Trash, X } from "lucide-react";

import type { Clip, Operation } from "@/lib/api";
import { allClipsVolume, commonVolume } from "@/lib/clip-volume";
import { formatMs } from "@/lib/timeline-math";
import IconButton from "@/components/ui/IconButton";
import VolumeField from "@/components/ui/VolumeField";

/** Right panel when several main-track clips are selected (Ctrl/Shift+click): act on all at once. */
export default function MultiClipPanel({
  clips,
  run,
  onDeselect,
}: {
  clips: Clip[];
  run: (ops: Operation[]) => Promise<boolean>;
  onDeselect: () => void;
}) {
  const total = clips.reduce((n, c) => n + (c.out_ms - c.in_ms), 0);
  return (
    <div>
      <div className="insp-head kind-main">
        <div className="insp-title">
          <strong>{clips.length} clip đang chọn</strong>
          <span className="muted insp-name">tổng {formatMs(total)}</span>
        </div>
        <IconButton icon={<X size={15} />} label="Bỏ chọn (Esc)" onClick={onDeselect} />
      </div>
      <div className="multi-body">
        <VolumeField
          label="Âm lượng"
          value={commonVolume(clips) ?? 0}
          hint="Đặt cùng một mức cho các clip đang chọn (một lần Ctrl+Z hoàn tác)"
          onCommit={(db) => {
            const ops = allClipsVolume(clips, db);
            if (ops.length) void run(ops);
          }}
        />
        {commonVolume(clips) === null && <span className="muted">Các clip đang có mức khác nhau.</span>}
        <button
          className="danger"
          onClick={() =>
            void run(clips.map((c) => ({ op: "delete_clip", clip_id: c.id }) as Operation)).then(
              (ok) => ok && onDeselect(),
            )
          }
          title="Xoá các clip đang chọn khỏi mạch chính (phím Delete); một lần Ctrl+Z khôi phục"
        >
          <Trash size={14} aria-hidden="true" /> Xoá {clips.length} clip
        </button>
        <p className="muted" style={{ margin: 0 }}>
          Ctrl+bấm: thêm hoặc bớt một clip. Shift+bấm: chọn liền một dãy.
        </p>
      </div>
    </div>
  );
}
