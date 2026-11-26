"use client";

import { useRef, useState } from "react";

import { errorMessage, uploadAsset, type Asset, type Job } from "@/lib/api";
import { formatMs } from "@/lib/timeline-math";

type Props = {
  assets: Asset[];
  ingestJobs: Map<string, Job>; // asset_id -> latest ingest job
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
          </div>
        );
      })}
    </aside>
  );
}
