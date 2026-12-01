"use client";

import {
  ChevronDown,
  ChevronRight,
  EighthNotes,
  Ellipsis,
  FileText,
  Film,
  Image as ImageIcon,
  Plus,
  Upload,
} from "lucide-react";
import { useRef, useState } from "react";

import { api, errorMessage, posterUrl, uploadAsset, type Asset, type Job, type Schemas } from "@/lib/api";
import { filterAssets, isFiltered, NO_FILTER, type AssetFilter } from "@/lib/asset-filter";
import { ASSET_DRAG } from "@/lib/dnd";
import { formatMs } from "@/lib/timeline-math";

import IconButton from "@/components/ui/IconButton";
import Menu, { MenuItem } from "@/components/ui/Menu";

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
  usedIds: ReadonlySet<string>; // assets in the open project's timeline (filter "Trong project này")
};

export default function AssetPanel(p: Props) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [uploads, setUploads] = useState<{ name: string; progress: number }[]>([]);
  const [showHidden, setShowHidden] = useState(false);
  const [filter, setFilter] = useState<AssetFilter>(NO_FILTER);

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

  const shown = filterAssets(p.assets, filter, p.usedIds);
  const visible = shown.filter((a) => !a.hidden);
  const hidden = shown.filter((a) => a.hidden);
  const filtered = isFiltered(filter);

  return (
    <aside className="panel lib" hidden={p.hidden}>
      <h2>Thư viện</h2>
      <div
        className="asset-drop"
        role="button"
        tabIndex={0}
        onClick={() => inputRef.current?.click()}
        onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && inputRef.current?.click()}
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault();
          void upload(e.dataTransfer.files);
        }}
      >
        <Upload size={15} aria-hidden="true" /> Thêm file: bấm, hoặc thả video, nhạc, ảnh vào đây
        <input
          ref={inputRef}
          type="file"
          accept="video/*,audio/*,image/png,image/jpeg,image/webp,.mkv,.mts,.m2ts"
          multiple
          hidden
          onChange={(e) => void upload(e.target.files)}
        />
      </div>

      <div className="lib-filter">
        <input
          type="search"
          value={filter.query}
          onChange={(e) => setFilter((f) => ({ ...f, query: e.target.value }))}
          onKeyDown={(e) => e.key === "Escape" && setFilter((f) => ({ ...f, query: "" }))}
          placeholder="Tìm theo tên… (không cần dấu)"
          aria-label="Tìm file trong thư viện"
        />
        <div className="row">
          <div className="seg" role="group" aria-label="Phạm vi">
            <button
              aria-pressed={filter.scope === "all"}
              onClick={() => setFilter((f) => ({ ...f, scope: "all" }))}
              title="Mọi file trong thư viện (dùng chung cho mọi project)"
            >
              Tất cả
            </button>
            <button
              aria-pressed={filter.scope === "project"}
              onClick={() => setFilter((f) => ({ ...f, scope: "project" }))}
              title="Chỉ các file đang dùng trên timeline của project này"
            >
              Trong project ({p.usedIds.size})
            </button>
          </div>
          <select
            value={filter.kind}
            onChange={(e) => setFilter((f) => ({ ...f, kind: e.target.value as AssetFilter["kind"] }))}
            aria-label="Loại file"
          >
            <option value="any">Mọi loại</option>
            <option value="video">Video</option>
            <option value="audio">Âm thanh</option>
            <option value="image">Ảnh</option>
          </select>
        </div>
        {filtered && (
          <div className="muted lib-filter-note">
            {visible.length} file khớp
            <button className="link-btn" onClick={() => setFilter(NO_FILTER)}>
              Bỏ lọc
            </button>
          </div>
        )}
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

      <div className="asset-grid">
        {visible.map((a) => (
          <AssetCard key={a.id} a={a} p={p}>
            {(close) => (
              <MenuItem close={close} onSelect={() => void setHidden(a, true)}>
                Ẩn khỏi thư viện (không xoá gì)
              </MenuItem>
            )}
          </AssetCard>
        ))}
      </div>

      {filtered && !visible.length && !hidden.length && <p className="muted">Không có file nào khớp.</p>}

      {hidden.length > 0 && (
        <button
          type="button"
          className="hidden-toggle"
          aria-expanded={showHidden}
          onClick={() => setShowHidden((v) => !v)}
        >
          {showHidden ? <ChevronDown size={14} aria-hidden="true" /> : <ChevronRight size={14} aria-hidden="true" />}
          Đã ẩn ({hidden.length})
        </button>
      )}
      {showHidden && (
        <div className="asset-grid">
          {hidden.map((a) => (
            <div key={a.id}>
              <AssetCard a={a} p={p}>
                {(close) => (
                  <MenuItem close={close} onSelect={() => void setHidden(a, false)}>
                    Hiện lại
                  </MenuItem>
                )}
              </AssetCard>
              <div className="asset-delete">
                <DeleteButton a={a} onDone={p.onChanged} onError={p.onError} />
              </div>
            </div>
          ))}
        </div>
      )}
    </aside>
  );
}

/** What a single "+" does for this kind of file (the most likely use). */
function primaryAdd(a: Asset, p: Props): { label: string; run: () => void } | null {
  if (!a.ref) return null;
  if (a.ref.still) return { label: "Thêm làm lớp phủ tại playhead", run: () => p.onAddOverlay(a.id) };
  if (!a.ref.has_video) return { label: "Thêm làm nhạc nền tại playhead", run: () => p.onAddMusic(a.id) };
  return { label: "Thêm vào mạch chính tại playhead", run: () => p.onInsertAtPlayhead(a.id) };
}

const busyJob = (j: Job | undefined) => j?.status === "queued" || j?.status === "running";

function AssetCard({ a, p, children }: { a: Asset; p: Props; children: (close: () => void) => React.ReactNode }) {
  const job = p.ingestJobs.get(a.id);
  const ready = a.status === "ready";
  const add = ready ? primaryAdd(a, p) : null;
  const still = !!a.ref?.still;
  const kindIcon = still ? (
    <ImageIcon size={13} aria-label="ảnh" />
  ) : a.ref && !a.ref.has_video ? (
    <EighthNotes size={13} aria-label="chỉ có tiếng" />
  ) : (
    <Film size={13} aria-label="video" />
  );
  const length = a.ref
    ? still
      ? `${a.ref.width}×${a.ref.height}`
      : formatMs(a.ref.duration_ms).replace(/\.\d+$/, "")
    : "";
  return (
    <div
      className={`asset-card${a.hidden ? " is-hidden" : ""}`}
      draggable={ready}
      title={ready ? "Kéo vào timeline hoặc khung hình để thêm" : undefined}
      onDragStart={(e) => {
        e.dataTransfer.setData(ASSET_DRAG, a.id);
        e.dataTransfer.effectAllowed = "copy";
      }}
    >
      <div className="asset-thumb">
        {a.has_poster || a.has_thumbnails ? (
          // eslint-disable-next-line @next/next/no-img-element -- local API image, no optimisation wanted
          <img src={posterUrl(a.id)} alt="" loading="lazy" width={64} height={36} draggable={false} />
        ) : (
          <span className="asset-thumb-icon">{kindIcon}</span>
        )}
      </div>
      <div className="asset-info">
        <div className="asset-name" title={a.original_name}>
          {a.original_name}
        </div>
        <div className="asset-meta muted">
          {kindIcon}
          <span>{length}</span>
          {a.ref && !a.ref.has_audio && !still && <span>· không tiếng</span>}
          {a.has_transcript && (
            <span title="Đã chép lời (xem ở panel Sửa theo lời)" className="asset-flag">
              <FileText size={12} aria-hidden="true" /> lời
            </span>
          )}
        </div>
        {a.status === "pending" && (
          <>
            <div className="muted asset-meta">
              {job?.status === "running" ? (job.message ?? "đang xử lý") : "chờ worker cpu…"}
            </div>
            <div className="progress">
              <div style={{ width: `${(job?.progress ?? 0) * 100}%` }} />
            </div>
          </>
        )}
        {a.status === "failed" && <div className="error asset-meta">Lỗi: {a.error}</div>}
        {ready && !still && <AnalysisStatus job={p.analyzeJobs.get(a.id)} />}
      </div>
      <div className="asset-actions">
        {add && <IconButton icon={<Plus size={15} />} label={add.label} onClick={add.run} />}
        <Menu label={`Thao tác với ${a.original_name}`} trigger={<Ellipsis size={15} aria-hidden="true" />} align="end">
          {(close) => (
            <>
              {ready && !still && (
                <MenuItem close={close} onSelect={() => p.onInsertAtPlayhead(a.id)}>
                  Thêm vào mạch chính tại playhead
                </MenuItem>
              )}
              {ready && !still && (
                <MenuItem close={close} onSelect={() => p.onAppend(a.id)}>
                  Thêm vào cuối mạch chính
                </MenuItem>
              )}
              {ready && a.ref?.has_video && (
                <MenuItem close={close} onSelect={() => p.onAddBroll(a.id)}>
                  Cảnh chèn (che kín hình) tại playhead
                </MenuItem>
              )}
              {ready && a.ref?.has_video && (
                <MenuItem close={close} onSelect={() => p.onAddOverlay(a.id)}>
                  Lớp phủ (nhỏ, chồng lên hình) tại playhead
                </MenuItem>
              )}
              {ready && a.ref?.has_audio && (
                <MenuItem close={close} onSelect={() => p.onAddMusic(a.id)}>
                  Nhạc nền / âm thanh tại playhead
                </MenuItem>
              )}
              {ready && !still && (
                <MenuItem close={close} disabled={busyJob(p.analyzeJobs.get(a.id))} onSelect={() => p.onAnalyze(a.id)}>
                  Phân tích lại (thumbnail, lời nói, chuyển cảnh)
                </MenuItem>
              )}
              {children(close)}
            </>
          )}
        </Menu>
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

function AnalysisStatus({ job }: { job: Job | undefined }) {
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
          ? "không có lời nói"
          : `${r.speech_segments} đoạn lời nói`,
      r?.scene_cuts != null ? `${r.scene_cuts} chuyển cảnh` : null,
    ]
      .filter(Boolean)
      .join(" · ");
  else text = `phân tích lỗi: ${job.error?.slice(-120) ?? job.status}`;
  return (
    <div className={`asset-meta ${job?.status === "failed" ? "error" : "muted"}`} title={text}>
      {text}
    </div>
  );
}
