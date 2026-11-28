"use client";

import { useRef, useState } from "react";

import { api, errorMessage, voiceSampleUrl, type Job, type Operation, type Schemas } from "@/lib/api";
import { allClipsVolume, commonVolume, type VolumeClip } from "@/lib/clip-volume";
import { formatMs } from "@/lib/timeline-math";
import VolumeField from "@/components/ui/VolumeField";

export type Voice = Schemas["VoiceOut"];
export type Narration = Schemas["NarrationOut"];
export type TTSStatus = Schemas["TTSStatusOut"];

type Props = {
  projectId: string;
  tts: TTSStatus | null;
  voices: Voice[];
  voiceId: string | null; // null = the model's own voice
  onVoice: (id: string | null) => void;
  onVoicesChanged: () => void;
  narration: Narration | null;
  job: Job | undefined; // latest "narrate" job of this project
  mark: { start: number; end: number } | null; // the marked I/O range, for a new voice sample
  onStart: (body: Schemas["NarrateIn"]) => Promise<void>;
  onError: (msg: string, kind?: "error" | "info") => void;
  onClose: () => void;
  clips: VolumeClip[]; // main track, for the volume of the original sound under the reading
  run: (ops: Operation[]) => Promise<boolean>;
};

const MIN_SAMPLE = 3000;
const MAX_SAMPLE = 15000;

/** Read captions aloud (local TTS) onto the "Lời đọc" track; also makes voices from a marked range. */
export default function NarrateBar(p: Props) {
  const [scope, setScope] = useState<"stale" | "all">("stale");
  const [voiceName, setVoiceName] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null); // a voice id: 2nd click deletes
  const audioRef = useRef<HTMLAudioElement>(null);
  const voice = p.voices.find((v) => v.id === p.voiceId);

  const counts = { none: 0, ok: 0, stale: 0, too_long: 0 };
  for (const ln of p.narration?.lines ?? []) counts[ln.status] += 1;
  const total = p.narration?.lines.length ?? 0;
  const todo = scope === "all" ? total : total - counts.ok;
  const running = p.job && (p.job.status === "queued" || p.job.status === "running");
  const markLen = p.mark ? p.mark.end - p.mark.start : 0;
  const markOk = markLen >= MIN_SAMPLE && markLen <= MAX_SAMPLE;
  // why "Lưu giọng" cannot be pressed yet, shown next to it (not only in the tooltip)
  const voiceHint = !p.mark
    ? "Đánh dấu vào (I) – ra (O) một đoạn 3–15 giây bạn nói rõ, không nhạc"
    : !markOk
      ? `Vùng đánh dấu dài ${formatMs(markLen)}: cần 3–15 giây`
      : !voiceName.trim()
        ? "Gõ tên cho giọng"
        : null;

  async function saveVoice() {
    if (!p.mark) return;
    setBusy(true);
    try {
      const { data, error } = await api.POST("/api/voices", {
        body: { name: voiceName.trim(), project_id: p.projectId, start_ms: p.mark.start, end_ms: p.mark.end },
      });
      if (!data) return p.onError(errorMessage(error));
      setVoiceName("");
      p.onVoicesChanged();
      p.onVoice(data.id);
      p.onError(`Đã lưu giọng "${data.name}": “${data.sample_text}”`, "info");
    } finally {
      setBusy(false);
    }
  }

  async function deleteVoice(id: string) {
    if (confirmDelete !== id) return setConfirmDelete(id);
    setConfirmDelete(null);
    const { error, response } = await api.DELETE("/api/voices/{voice_id}", { params: { path: { voice_id: id } } });
    if (!response.ok) return p.onError(errorMessage(error));
    p.onVoice(null);
    p.onVoicesChanged();
    p.onError("Đã xoá giọng. Các câu đã đọc bằng giọng đó vẫn giữ nguyên.", "info");
  }

  if (p.tts && !p.tts.installed) {
    return (
      <div className="tl-tools" style={{ background: "var(--panel-2)" }}>
        <strong>Đọc phụ đề</strong>
        <span className="muted">{p.tts.hint}</span>
        <span style={{ flex: 1 }} />
        <button onClick={p.onClose}>Đóng</button>
      </div>
    );
  }

  return (
    <div className="tl-tools" style={{ background: "var(--panel-2)" }}>
      <strong>Đọc phụ đề</strong>
      <label className="row">
        giọng
        <select value={p.voiceId ?? ""} onChange={(e) => p.onVoice(e.target.value || null)} aria-label="Giọng đọc">
          <option value="">Giọng tự động của model</option>
          {p.voices.map((v) => (
            <option key={v.id} value={v.id} title={v.sample_text}>
              {v.name}
            </option>
          ))}
        </select>
      </label>
      {voice && (
        <>
          <button
            onClick={() => {
              const a = audioRef.current;
              if (!a) return;
              a.src = voiceSampleUrl(voice.id);
              void a.play();
            }}
            title={`Nghe mẫu giọng (${(voice.duration_ms / 1000).toFixed(1)} giây): “${voice.sample_text}”`}
            aria-label="Nghe mẫu giọng"
          >
            ▶ mẫu
          </button>
          <button
            className="danger"
            onClick={() => void deleteVoice(voice.id)}
            onBlur={() => setConfirmDelete(null)}
            title="Xoá giọng này (không hoàn tác được; các câu đã đọc vẫn giữ)"
          >
            {confirmDelete === voice.id ? "Xoá thật?" : "Xoá giọng"}
          </button>
          <audio ref={audioRef} hidden />
        </>
      )}
      <label className="row">
        <select value={scope} onChange={(e) => setScope(e.target.value as "stale" | "all")} aria-label="Câu nào">
          <option value="stale">câu chưa đọc hoặc đã sửa</option>
          <option value="all">tất cả phụ đề</option>
        </select>
      </label>
      <button
        className="primary"
        disabled={busy || !!running || todo === 0}
        onClick={() => void p.onStart({ voice_id: p.voiceId, only_stale: scope === "stale" })}
        title="Đọc bằng giọng đã chọn (chạy trên máy, ~2 giây mỗi câu); xong thì đặt vào track Lời đọc, một lần Ctrl+Z bỏ hết"
      >
        {running ? `Đang đọc… ${Math.round((p.job?.progress ?? 0) * 100)}%` : `Đọc ${todo} câu`}
      </button>
      <span className="muted">
        {total} câu: {counts.ok} đã đọc
        {counts.stale > 0 && `, ${counts.stale} đã sửa chữ`}
        {counts.too_long > 0 && `, ${counts.too_long} dài quá (rút gọn chữ rồi đọc lại)`}
      </span>
      <span className="tl-sep" aria-hidden="true" />
      <VolumeField
        label="Tiếng gốc"
        value={commonVolume(p.clips) ?? 0}
        disabled={!p.clips.length}
        hint="Âm lượng mọi clip ở mạch chính (tiếng gốc dưới lời đọc). Nút loa: tắt hẳn. Hoàn tác được"
        onCommit={(db) => {
          const ops = allClipsVolume(p.clips, db);
          if (ops.length) void p.run(ops);
        }}
      />
      <span className="tl-sep" aria-hidden="true" />
      <input
        value={voiceName}
        onChange={(e) => setVoiceName(e.target.value)}
        placeholder="tên giọng mới"
        aria-label="Tên giọng mới"
        style={{ width: 110 }}
      />
      <button
        disabled={busy || !voiceName.trim() || !markOk}
        onClick={() => void saveVoice()}
        title={
          markOk
            ? `Lấy giọng từ vùng đánh dấu (${formatMs(markLen)}). Chỉ dùng giọng của bạn hoặc người đã đồng ý`
            : "Đánh dấu vào–ra (I/O) một đoạn 3–15 giây chỉ có một người nói rõ, không nhạc"
        }
      >
        Lưu giọng từ vùng đánh dấu
      </button>
      {voiceHint && <span className="muted">{voiceHint}</span>}
      <span style={{ flex: 1 }} />
      <button onClick={p.onClose}>Đóng</button>
    </div>
  );
}
