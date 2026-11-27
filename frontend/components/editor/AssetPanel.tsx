"use client";

import { useRef, useState } from "react";

import { api, errorMessage, posterUrl, uploadAsset, type Asset, type Job, type Schemas } from "@/lib/api";
import { formatMs } from "@/lib/timeline-math";

type Usage = Schemas["AssetUsageOut"];

type Props = {
  assets: Asset[]; // includes hidden ones (shown in a separate section)
  ingestJobs: Map<string, Job>; // asset_id -> latest ingest job
  analyzeJobs: Map<string, Job>; // asset_id -> latest analysis job
  onAnalyze: (assetId: string) => void;
  onUploaded: () => void;
  onChanged: () => void; // hidden / unhidden / deleted
  onAppend: (assetId: string) => void;
  onInsertAtPlayhead: (assetId: string) => void;
  onAddMusic: (assetId: string) => void;
  onAddBroll: (assetId: string) => void;
  onAddOverlay: (assetId: string) => void;
  onError: (msg: string) => void;
  hidden?: boolean;
};

export default function AssetPanel(p: Props) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [uploads, setUploads] = useState<{ name: string; progress: number }[]>([]);
  const [showHidden, setShowHidden] = useState(false);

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

  async function setHidden(a: Asset, hidden: boolean) {
    const path = hidden ? "/api/assets/{asset_id}/hide" : "/api/assets/{asset_id}/unhide";
    const { error } = await api.POST(path, { params: { path: { asset_id: a.id } } });
    if (error) p.onError(errorMessage(error));
    p.onChanged();
  }

  const visible = p.assets.filter((a) => !a.hidden);
  const hidden = p.assets.filter((a) => a.hidden);

  return (
    <aside className="panel lib" hidden={p.hidden}>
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
          accept="video/*,audio/*,image/png,image/jpeg,image/webp,.mkv,.mts,.m2ts"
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

      {visible.map((a) => (
        <AssetCard key={a.id} a={a} p={p}>
          <button title="Ẩn khỏi thư viện (không xoá gì, khôi phục được)" onClick={() => setHidden(a, true)}>
            Ẩn
          </button>
        </AssetCard>
      ))}

      {hidden.length > 0 && (
        <div className="hidden-toggle" onClick={() => setShowHidden((s) => !s)}>
          {showHidden ? "▾" : "▸"} Đã ẩn ({hidden.length})
        </div>
      )}
      {showHidden &&
        hidden.map((a) => (
          <AssetCard key={a.id} a={a} p={p}>
            <button onClick={() => setHidden(a, false)}>Hiện lại</button>
            <DeleteButton a={a} onDone={p.onChanged} onError={p.onError} />
          </AssetCard>
        ))}
    </aside>
  );
}

function AssetCard({ a, p, children }: { a: Asset; p: Props; children: React.ReactNode }) {
  const job = p.ingestJobs.get(a.id);
  return (
    <div className="asset" style={a.hidden ? { opacity: 0.75 } : undefined}>
      {a.has_thumbnails && (
        // eslint-disable-next-line @next/next/no-img-element -- local API image, no optimisation wanted
        <img className="asset-poster" src={posterUrl(a.id)} alt="" loading="lazy" />
      )}
      <div className="asset-name">{a.original_name}</div>
      <div className="muted mono">
        {(a.size_bytes / 1e6).toFixed(1)} MB
        {a.ref && (a.ref.still ? " · ảnh" : ` · ${formatMs(a.ref.duration_ms)}`)}
        {a.ref?.width && ` · ${a.ref.width}×${a.ref.height}`}
        {a.ref && !a.ref.has_audio && !a.ref.still && " · không tiếng"}
        {a.ref && !a.ref.has_video && " · chỉ có tiếng"}
      </div>
      {a.status === "pending" && (
        <>
          <div className="muted">{job?.status === "running" ? (job.message ?? "đang xử lý") : "chờ worker cpu…"}</div>
          <div className="progress">
            <div style={{ width: `${(job?.progress ?? 0) * 100}%` }} />
          </div>
        </>
      )}
      {a.status === "failed" && <div className="error">Lỗi: {a.error}</div>}
      {a.status === "ready" && (
        <div className="row" style={{ marginTop: 6 }}>
          {!a.ref?.still && <button onClick={() => p.onAppend(a.id)}>+ Cuối</button>}
          {!a.ref?.still && <button onClick={() => p.onInsertAtPlayhead(a.id)}>+ Tại playhead</button>}
          {a.ref?.has_video && (
            <button
              title="Chèn làm cảnh minh hoạ che kín hình chính tại playhead; gắn vào clip nên đi theo khi cắt"
              onClick={() => p.onAddBroll(a.id)}
            >
              ▣ {a.ref?.still ? "Cảnh chèn" : "B-roll"}
            </button>
          )}
          {a.ref?.has_video && (
            <button
              title="Đặt nhỏ ở góc, chồng lên hình (logo, ảnh, video hình-trong-hình); kéo trên preview để dời, đổi cỡ"
              onClick={() => p.onAddOverlay(a.id)}
            >
              ◳ Lớp phủ
            </button>
          )}
          {a.ref?.has_audio && (
            <button
              title="Đặt làm nhạc nền / âm thanh trên track riêng, bắt đầu tại playhead"
              onClick={() => p.onAddMusic(a.id)}
            >
              ♪ Nhạc nền
            </button>
          )}
        </div>
      )}
      {a.status === "ready" && !a.ref?.still && (
        <AnalysisStatus job={p.analyzeJobs.get(a.id)} onRun={() => p.onAnalyze(a.id)} />
      )}
      {a.has_transcript && (
        <div className="muted" style={{ fontSize: 12 }} title="Xem ở tab Lời thoại khi clip nằm trên timeline">
          ✎ đã chép lời
        </div>
      )}
      <div className="row" style={{ marginTop: 6 }}>
        {children}
      </div>
    </div>
  );
}

/** Two-step permanent delete: first check usage, then confirm. No browser dialogs. */
function DeleteButton({ a, onDone, onError }: { a: Asset; onDone: () => void; onError: (m: string) => void }) {
  const [usage, setUsage] = useState<Usage | null>(null);
  const [busy, setBusy] = useState(false);

  async function check() {
    setBusy(true);
    const { data, error } = await api.GET("/api/assets/{asset_id}/usage", { params: { path: { asset_id: a.id } } });
    setBusy(false);
    if (data) setUsage(data);
    else onError(errorMessage(error));
  }

  async function remove() {
    setBusy(true);
    const { error } = await api.DELETE("/api/assets/{asset_id}", { params: { path: { asset_id: a.id } } });
    setBusy(false);
    if (error) onError(errorMessage(error));
    onDone();
  }

  if (!usage) {
    return (
      <button className="danger" disabled={busy} onClick={check}>
        Xoá hẳn…
      </button>
    );
  }
  if (!usage.deletable) {
    return (
      <div className="muted" style={{ fontSize: 12 }}>
        Không xoá được — đang dùng trong{" "}
        {usage.projects
          .map((u) => `"${u.name}" (${u.in_current ? "bản hiện tại" : `lịch sử v${u.versions.join(", v")}`})`)
          .join("; ")}
        . Xoá các project đó trước, hoặc cứ để ẩn.
      </div>
    );
  }
  return (
    <>
      <button className="danger" disabled={busy} onClick={remove}>
        Bấm để xoá vĩnh viễn
      </button>
      <button onClick={() => setUsage(null)}>Thôi</button>
      <div className="muted" style={{ fontSize: 12, width: "100%" }}>
        Xoá file gốc, proxy, thumbnail và kết quả phân tích. Không hoàn tác được.
      </div>
    </>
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
      <button disabled={busy} onClick={onRun} title="Chạy lại: thumbnail, tìm lời nói/khoảng lặng, chuyển cảnh">
        ↻
      </button>
    </div>
  );
}
