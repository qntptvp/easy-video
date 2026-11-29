"use client";

import { API_URL, api, errorMessage, renderOutputUrl, type Job, type Operation } from "@/lib/api";
import { formatMs } from "@/lib/timeline-math";

type Props = {
  projectId: string;
  version: number;
  canRender: boolean;
  jobs: Job[];
  onError: (msg: string) => void;
  onChanged: () => void;
  /** captions of the current timeline: how many, and whether they are burnt into renders */
  captions: number;
  captionsMuted: boolean;
  run: (ops: Operation[]) => Promise<boolean>;
  onYouTube: (renderJobId: string) => void; // open the upload draft of this render
};

const STATUS_VI: Record<Job["status"], string> = {
  queued: "đang chờ worker gpu",
  running: "đang render",
  succeeded: "xong",
  failed: "lỗi",
  waiting_quota: "chờ hạn mức",
  cancelled: "đã huỷ",
};

export default function RenderPanel({
  projectId,
  version,
  canRender,
  jobs,
  onError,
  onChanged,
  captions,
  captionsMuted,
  run,
  onYouTube,
}: Props) {
  const srtUrl = (v: number) => `${API_URL}/api/projects/${projectId}/captions.srt?version=${v}`;
  async function render() {
    const { error } = await api.POST("/api/projects/{project_id}/renders", {
      params: { path: { project_id: projectId } },
      body: { version },
    });
    if (error) onError(errorMessage(error));
    onChanged();
  }

  async function cancel(id: string) {
    const { error } = await api.POST("/api/jobs/{job_id}/cancel", { params: { path: { job_id: id } } });
    if (error) onError(errorMessage(error));
    onChanged();
  }

  // not undoable (a file, not a timeline edit): confirm; the version stays, so it can be rendered again
  async function deleteFile(id: string, v: number | undefined) {
    if (
      !window.confirm(
        `Xoá file MP4 của bản render v${v ?? "?"}? Phiên bản timeline vẫn còn, muốn có lại thì render lại.`,
      )
    )
      return;
    const { error } = await api.DELETE("/api/jobs/{job_id}/output", { params: { path: { job_id: id } } });
    if (error) onError(errorMessage(error));
    onChanged();
  }

  async function retry(id: string) {
    const { error } = await api.POST("/api/jobs/{job_id}/retry", { params: { path: { job_id: id } } });
    if (error) onError(errorMessage(error));
    onChanged();
  }

  return (
    <div style={{ marginTop: 20 }}>
      <h2>Render</h2>
      {captions > 0 ? (
        <label
          className="row render-opt"
          title="Cùng một cài đặt với biểu tượng con mắt ở đầu làn Phụ đề trên timeline"
        >
          <input
            type="checkbox"
            checked={!captionsMuted}
            onChange={() => void run([{ op: "set_caption_track", muted: !captionsMuted }])}
          />
          In phụ đề vào video ({captions} câu)
        </label>
      ) : (
        <div className="muted render-opt">Project chưa có phụ đề.</div>
      )}
      {captions > 0 && !captionsMuted && (
        <div className="muted render-hint">
          Sẽ upload file SRT lên YouTube? Bỏ chọn ô trên, kẻo phụ đề hiện hai lần.
        </div>
      )}
      <button className="primary" disabled={!canRender} onClick={render}>
        Render MP4 (phiên bản {version})
      </button>
      <div className="list" style={{ marginTop: 10 }}>
        {jobs.map((j) => {
          const r = j.result as {
            version?: number;
            encoder?: string;
            duration_ms?: number;
            captions?: number;
            captions_burnt?: boolean;
            file_deleted?: boolean;
          } | null;
          const v = (j.payload as { version?: number }).version;
          return (
            <div key={j.id} className="asset">
              <div className="row" style={{ justifyContent: "space-between" }}>
                <span>
                  v{v} · {STATUS_VI[j.status]}
                </span>
                <span className="muted">{new Date(j.created_at).toLocaleTimeString("vi-VN")}</span>
              </div>
              {(j.status === "running" || j.status === "queued") && (
                <>
                  <div className="progress">
                    <div style={{ width: `${j.progress * 100}%` }} />
                  </div>
                  <button className="danger" disabled={j.cancel_requested} onClick={() => cancel(j.id)}>
                    Huỷ
                  </button>
                </>
              )}
              {j.status === "succeeded" && r?.file_deleted && (
                <div className="muted render-hint">File đã xoá. Render lại phiên bản này nếu cần.</div>
              )}
              {j.status === "succeeded" && r && !r.file_deleted && (
                <>
                  <div className="row">
                    <a href={renderOutputUrl(j.id)} download>
                      Tải MP4
                    </a>
                    {/* the SRT of the same version, so its timing matches this file;
                        renders made before captions were recorded: offered anyway */}
                    {v !== undefined && (r.captions === undefined || r.captions > 0) && (
                      <a href={srtUrl(v)} download title="Phụ đề của đúng phiên bản này, để upload lên YouTube">
                        Tải SRT
                      </a>
                    )}
                    <span className="muted mono">
                      {r.duration_ms !== undefined && formatMs(r.duration_ms)} · {r.encoder}
                    </span>
                  </div>
                  <button
                    onClick={() => onYouTube(j.id)}
                    title="Soạn bản đăng (tiêu đề, mô tả, chế độ…), xem lại rồi mới gửi"
                  >
                    Đăng lên YouTube…
                  </button>
                  <button
                    className="danger"
                    onClick={() => void deleteFile(j.id, v)}
                    title="Xoá file MP4 để lấy lại chỗ trống (không xoá được khi bản nháp đăng YouTube của nó chưa đăng xong)"
                  >
                    Xoá file
                  </button>
                  {r.captions !== undefined && r.captions > 0 && (
                    <div className="muted render-hint">
                      {r.captions_burnt ? "Phụ đề đã in vào video" : "Phụ đề không in vào video (dùng file SRT)"}
                    </div>
                  )}
                </>
              )}
              {(j.status === "failed" || j.status === "cancelled") && (
                <>
                  {j.error && (
                    <div className="error mono" style={{ fontSize: 11, whiteSpace: "pre-wrap" }}>
                      {j.error.slice(-400)}
                    </div>
                  )}
                  <button onClick={() => retry(j.id)}>Chạy lại</button>
                </>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
