"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { api, type Project } from "@/lib/api";

import ThumbnailSetter from "./ThumbnailSetter";
import YouTubeComments from "./YouTubeComments";
import {
  errorText,
  PRIVACY_VI,
  studioUrl,
  UPLOAD_STATUS_VI,
  videoUrl,
  youtubePost,
  type Upload,
  type YouTubeStatus,
} from "@/lib/youtube";

/** "YouTube" page: connect the channel (Y1) and see what was sent from the app (Y2). */
export default function YouTubePanel() {
  const [st, setSt] = useState<YouTubeStatus | null>(null);
  const [uploads, setUploads] = useState<Upload[]>([]);
  const [projects, setProjects] = useState<Project[]>([]);
  const [note, setNote] = useState<string | null>(null);
  const [confirmOff, setConfirmOff] = useState(false);

  const load = useCallback(async () => {
    const [s, u] = await Promise.all([api.GET("/api/youtube/status"), api.GET("/api/youtube/uploads")]);
    if (s.data) setSt(s.data);
    if (u.data) setUploads(u.data);
  }, []);
  useEffect(() => {
    // loads from the API after mount (setState happens when the answer arrives)
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
    void api.GET("/api/projects").then(({ data }) => data && setProjects(data));
  }, [load]);
  // while signing in or uploading: refresh
  const busy = !!st?.login_pending || uploads.some((u) => u.status === "queued" || u.status === "uploading");
  useEffect(() => {
    if (!busy) return;
    const t = window.setInterval(() => void load(), 2000);
    return () => window.clearInterval(t);
  }, [busy, load]);

  async function connect() {
    const r = await youtubePost("/api/youtube/login");
    if (!r.ok) return setNote(await errorText(r));
    const { url } = (await r.json()) as { url: string };
    window.open(url, "_blank", "noopener");
    setNote("Đã mở trang đăng nhập Google ở tab mới: chọn tài khoản của kênh, cho phép, rồi quay lại đây.");
    void load();
  }

  async function uploadClient(file: File | undefined) {
    if (!file) return;
    const r = await youtubePost("/api/youtube/client", undefined, await file.arrayBuffer());
    setNote(r.ok ? "Đã lưu file client. Giờ bấm Kết nối kênh." : await errorText(r));
    void load();
  }

  const names = new Map(projects.map((p) => [p.id, p.name]));

  return (
    <div className="list">
      <section className="card" aria-labelledby="yt-conn">
        <h2 id="yt-conn">Kênh YouTube</h2>
        {!st ? (
          <p className="muted">…</p>
        ) : st.connected ? (
          <div className="row">
            <span className="dot dot-ok" aria-hidden="true" />
            <span>
              Đã kết nối: <strong>{st.channel_title ?? "(không đọc được tên kênh)"}</strong>
              {st.verified === true && <span className="muted"> · đã xác minh</span>}
            </span>
            <span style={{ flex: 1 }} />
            {confirmOff ? (
              <>
                <span className="muted">Ngắt kết nối và thu hồi quyền của app?</span>
                <button
                  className="danger"
                  onClick={() => void youtubePost("/api/youtube/disconnect").then(() => load())}
                >
                  Ngắt kết nối
                </button>
                <button onClick={() => setConfirmOff(false)}>Thôi</button>
              </>
            ) : (
              <button onClick={() => setConfirmOff(true)}>Ngắt kết nối…</button>
            )}
          </div>
        ) : (
          <>
            {!st.has_client ? (
              <p>
                Bước 1: chọn file <code>client_secret_….json</code> của OAuth client loại <em>Desktop app</em> trong
                project Google Cloud của bạn (hướng dẫn: <code>docs/youtube-setup.md</code>).{" "}
                <input
                  type="file"
                  accept="application/json,.json"
                  onChange={(e) => void uploadClient(e.target.files?.[0])}
                />
              </p>
            ) : (
              <p className="row">
                <span className="dot dot-bad" aria-hidden="true" />
                Chưa kết nối{st.project_id ? ` (project Google: ${st.project_id})` : ""}.
                <button className="primary" disabled={st.login_pending} onClick={() => void connect()}>
                  {st.login_pending ? "Đang chờ đăng nhập…" : "Kết nối kênh"}
                </button>
              </p>
            )}
          </>
        )}
        {st?.connected && st.verified === false && (
          <p className="row">
            <span>
              Kênh <strong>chưa xác minh số điện thoại</strong>: chưa đặt được ảnh thu nhỏ tự chọn và chưa đăng được
              video dài hơn 15 phút.{" "}
              <a href="https://www.youtube.com/verify" target="_blank" rel="noreferrer">
                Xác minh tại youtube.com/verify
              </a>{" "}
              (bạn tự làm; YouTube có thể mất tới 24 giờ).
            </span>
            <button
              onClick={() =>
                void api
                  .GET("/api/youtube/status", { params: { query: { refresh: true } } })
                  .then(({ data }) => data && setSt(data))
              }
            >
              Kiểm tra lại
            </button>
          </p>
        )}
        {st?.error && <p className="error">{st.error}</p>}
        {st?.login_error && !st.connected && <p className="error">{st.login_error}</p>}
        {note && <p className="muted">{note}</p>}
        <p className="muted">
          Video: app chỉ đăng khi bạn bấm Đăng sau màn Xem lại (trợ lý chỉ soạn nháp). Bình luận: trợ lý chỉ tự trả lời
          khi bạn bật Tự trả lời, theo bộ quy tắc. App không xoá gì trên YouTube.
        </p>
      </section>

      {st?.connected && <YouTubeComments />}

      <section className="card" aria-labelledby="yt-list">
        <h2 id="yt-list">Video từ app</h2>
        {!uploads.length && (
          <p className="muted">Chưa có. Trong editor: Xuất video → bản render đã xong → Đăng lên YouTube…</p>
        )}
        {uploads.length > 0 && (
          <table className="agent-table">
            <thead>
              <tr>
                <th>Project</th>
                <th>Tiêu đề</th>
                <th>Chế độ</th>
                <th>Trạng thái</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {uploads.map((u) => (
                <tr key={u.id}>
                  <td>
                    <Link href={`/projects/${u.project_id}`}>{names.get(u.project_id) ?? "project"}</Link>
                    <span className="muted"> · v{u.version}</span>
                  </td>
                  <td>{u.draft.title || <span className="muted">(chưa có tiêu đề)</span>}</td>
                  <td>
                    {u.draft.publish_at
                      ? `hẹn ${new Date(u.draft.publish_at).toLocaleString("vi-VN")}`
                      : PRIVACY_VI[u.draft.privacy].split(" (")[0]}
                  </td>
                  <td className={u.status === "failed" ? "error" : ""}>
                    {UPLOAD_STATUS_VI[u.status]}
                    {u.drafted_by === "agent" && u.status === "draft" && <span className="muted"> (trợ lý soạn)</span>}
                    {u.error && <div className="error">{u.error.slice(-200)}</div>}
                    {u.warnings.map((w) => (
                      <div key={w} className="error">
                        {w}
                      </div>
                    ))}
                  </td>
                  <td>
                    {u.video_id && u.warnings.some((w) => w.startsWith("ảnh thu nhỏ")) && (
                      <ThumbnailSetter upload={u} onDone={() => void load()} />
                    )}
                    {u.video_id && (
                      <span className="row">
                        <a href={videoUrl(u.video_id)} target="_blank" rel="noreferrer">
                          Xem
                        </a>
                        <a href={studioUrl(u.video_id)} target="_blank" rel="noreferrer">
                          Studio
                        </a>
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}
