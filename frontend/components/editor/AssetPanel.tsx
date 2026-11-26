"use client";

import { useRef, useState } from "react";

import { errorMessage, uploadAsset, type Asset, type Job } from "@/lib/api";
import { formatMs } from "@/lib/timeline-math";

type Props = {
  assets: Asset[];
  ingestJobs: Map<string, Job>; // asset_id -> latest ingest job
  analyzeJobs: Map<string, Job>; // asset_id -> latest analysis job
  onAnalyze: (assetId: string) => void;
  onUploaded: () => void;
  onAppend: (assetId: string) => void;
  onInsertAtPlayhead: (assetId: string) => void;
  onError: (msg: string) => void;
};

export default function AssetPanel(p: Props) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [uploads, setUploads] = useState<{ name: string; progress: number }[]>([]);

  async function upload(files: FileList | null) {
    if (!files) return;
    for (const file of Array.from(files)) {
      setUploads((u) => [...u, { name: file.name, progress: 0 }]);
      try {
        await uploadAsset(file, (progress) =>
          setUploads((u) => u.map((x) => (x.name === file.name ? { ...x, progress } : x))),
        );
        p.onUploaded();
      } catch (e) {
        p.onError(errorMessage(e instanceof Error ? e.message : e));
      } finally {
        setUploads((u) => u.filter((x) => x.name !== file.name));
      }
    }
    if (inputRef.current) inputRef.current.value = "";
  }

  return (
    <aside className="panel lib">
      <h2>Thư viện</h2>
      <div
        className="asset"
        style={{ textAlign: "center", borderStyle: "dashed", cursor: "pointer" }}
        onClick={() => inputRef.current?.click()}
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault();
          void upload(e.dataTransfer.files);
        }}
      >
        Bấm hoặc thả file video/audio vào đây
        <input
          ref={inputRef}
          type="file"
          accept="video/*,audio/*,.mkv,.mts,.m2ts"
          multiple
          hidden
          onChange={(e) => void upload(e.target.files)}
        />
      </div>

      {uploads.map((u) => (
        <div key={u.name} className="asset">
          <div className="asset-name">{u.name}</div>
          <div className="muted">đang tải lên {Math.round(u.progress * 100)}%</div>
          <div className="progress">
            <div style={{ width: `${u.progress * 100}%` }} />
          </div>
        </div>
      ))}

      {p.assets.map((a) => {
        const job = p.ingestJobs.get(a.id);
        return (
          <div key={a.id} className="asset">
            <div className="asset-name">{a.original_name}</div>
            <div className="muted mono">
              {(a.size_bytes / 1e6).toFixed(1)} MB
              {a.ref && ` · ${formatMs(a.ref.duration_ms)}`}
              {a.ref?.width && ` · ${a.ref.width}×${a.ref.height}`}
              {a.ref && !a.ref.has_audio && " · không tiếng"}
            </div>
            {a.status === "pending" && (
              <>
                <div className="muted">
                  {job?.status === "running" ? (job.message ?? "đang xử lý") : "chờ worker cpu…"}
                </div>
                <div className="progress">
                  <div style={{ width: `${(job?.progress ?? 0) * 100}%` }} />
                </div>
              </>
            )}
            {a.status === "failed" && <div className="error">Lỗi: {a.error}</div>}
            {a.status === "ready" && (
              <div className="row" style={{ marginTop: 6 }}>
                <button onClick={() => p.onAppend(a.id)}>+ Cuối</button>
                <button onClick={() => p.onInsertAtPlayhead(a.id)}>+ Tại playhead</button>
              </div>
            )}
            {a.status === "ready" && <AnalysisStatus job={p.analyzeJobs.get(a.id)} onRun={() => p.onAnalyze(a.id)} />}
          </div>
        );
      })}
    </aside>
  );
}

function AnalysisStatus({ job, onRun }: { job: Job | undefined; onRun: () => void }) {
  const r = job?.result as { speech_segments?: number | null; scene_cuts?: number | null } | null | undefined;
  let text: string;
  if (!job) text = "chưa phân tích";
  else if (job.status === "queued") text = "chờ phân tích…";
  else if (job.status === "running") text = `${job.message ?? "đang phân tích"} ${Math.round(job.progress * 100)}%`;
  else if (job.status === "succeeded")
    text = [
      r?.speech_segments == null
        ? "không có tiếng"
        : r.speech_segments === 0
          ? "không có lời nói — tự cắt sẽ bỏ qua file này"
          : `${r.speech_segments} đoạn lời nói`,
      r?.scene_cuts != null ? `${r.scene_cuts} chuyển cảnh` : null,
    ]
      .filter(Boolean)
      .join(" · ");
  else text = `phân tích lỗi: ${job.error?.slice(-120) ?? job.status}`;
  const busy = job?.status === "queued" || job?.status === "running";
  return (
    <div className="row muted" style={{ marginTop: 4, fontSize: 12 }}>
      <span style={{ flex: 1 }}>{text}</span>
      <button disabled={busy} onClick={onRun} title="Chạy lại tìm lời nói/khoảng lặng và chuyển cảnh">
        ↻
      </button>
    </div>
  );
}
