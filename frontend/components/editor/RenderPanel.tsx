"use client";

import { api, errorMessage, renderOutputUrl, type Job } from "@/lib/api";
import { formatMs } from "@/lib/timeline-math";

type Props = {
  projectId: string;
  version: number;
  canRender: boolean;
  jobs: Job[];
  onError: (msg: string) => void;
  onChanged: () => void;
};

const STATUS_VI: Record<Job["status"], string> = {
  queued: "đang chờ worker gpu",
  running: "đang render",
  succeeded: "xong",
  failed: "lỗi",
  waiting_quota: "chờ hạn mức",
  cancelled: "đã huỷ",
};

export default function RenderPanel({ projectId, version, canRender, jobs, onError, onChanged }: Props) {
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

  async function retry(id: string) {
    const { error } = await api.POST("/api/jobs/{job_id}/retry", { params: { path: { job_id: id } } });
    if (error) onError(errorMessage(error));
    onChanged();
  }

  return (
    <div style={{ marginTop: 20 }}>
      <h2>Render</h2>
      <button className="primary" disabled={!canRender} onClick={render}>
        Render MP4 (phiên bản {version})
      </button>
      <div className="list" style={{ marginTop: 10 }}>
        {jobs.map((j) => {
          const r = j.result as { version?: number; encoder?: string; duration_ms?: number } | null;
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
              {j.status === "succeeded" && r && (
                <div className="row">
                  <a href={renderOutputUrl(j.id)} download>
                    Tải MP4
                  </a>
                  <span className="muted mono">
                    {r.duration_ms !== undefined && formatMs(r.duration_ms)} · {r.encoder}
                  </span>
                </div>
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
