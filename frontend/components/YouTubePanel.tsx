"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { api, type Project } from "@/lib/api";
import type { Profile } from "@/lib/profiles";

import ThumbnailSetter from "./ThumbnailSetter";
import YouTubeComments from "./YouTubeComments";
import YouTubeStats from "./YouTubeStats";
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

/** "YouTube" page: connect each profile's channel (Y1, P5: one channel per profile) and see
 * what was sent from the app (Y2) and the comments (Y4) of that channel. */
export default function YouTubePanel() {
  const [st, setSt] = useState<YouTubeStatus | null>(null);
  const [uploads, setUploads] = useState<Upload[]>([]);
  const [projects, setProjects] = useState<Project[]>([]);
  const [note, setNote] = useState<string | null>(null);
  const [confirmOff, setConfirmOff] = useState(false);
  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [profileId, setProfileId] = useState<string | null>(null);

  const load = useCallback(async () => {
    const q = { params: { query: { profile_id: profileId ?? undefined } } };
    const [s, u] = await Promise.all([api.GET("/api/youtube/status", q), api.GET("/api/youtube/uploads")]);
    if (s.data) {
      setSt(s.data);
      setProfileId((v) => v ?? s.data.profile_id);
    }
    if (u.data) setUploads(u.data);
  }, [profileId]);
  useEffect(() => {
    // loads from the API after mount (setState happens when the answer arrives)
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);
  useEffect(() => {
    void api.GET("/api/projects").then(({ data }) => data && setProjects(data));
    void api.GET("/api/profiles").then(({ data }) => data && setProfiles(data));
  }, []);
  // while signing in or uploading: refresh
  const busy = !!st?.login_pending || uploads.some((u) => u.status === "queued" || u.status === "uploading");
  useEffect(() => {
    if (!busy) return;
    const t = window.setInterval(() => void load(), 2000);
    return () => window.clearInterval(t);
  }, [busy, load]);

  async function connect() {
    const r = await youtubePost(`/api/youtube/login?profile_id=${profileId}`);
    if (!r.ok) return setNote(await errorText(r));
    const { url } = (await r.json()) as { url: string };
    window.open(url, "_blank", "noopener");
    setNote("Đã mở trang đăng nhập Google ở tab mới: chọn tài khoản của kênh, cho phép, rồi quay lại đây.");
    void load();
  }

  async function uploadClient(file: File | undefined) {
    if (!file) return;
    const r = await youtubePost(`/api/youtube/client?profile_id=${profileId}`, undefined, await file.arrayBuffer());
    setNote(r.ok ? "Đã lưu file client. Giờ bấm Kết nối kênh." : await errorText(r));
    void load();
  }

  const names = new Map(projects.map((p) => [p.id, p.name]));
  const ofProfile = new Set(projects.filter((p) => p.profile_id === profileId).map((p) => p.id));
  const shown = uploads.filter((u) => ofProfile.has(u.project_id));

  const profileSelect = profiles.length > 1 && (
    <label className="row">
      <span className="muted">Hồ sơ</span>
      <select
        value={profileId ?? ""}
        onChange={(e) => {
          setProfileId(e.target.value);
          setSt(null);
          setConfirmOff(false);
          setNote(null);
        }}
      >
        {profiles.map((p) => (
          <option key={p.id} value={p.id}>
            {p.name}
          </option>
        ))}
      </select>
    </label>
  );

  return (
    <div className="yt">
      <header className="page-head">
        <h1>YouTube</h1>
        {profileSelect}
        {st?.connected && (
          <>
            <span className="yt-conn">
              <span className="dot dot-ok" aria-hidden="true" />
              <strong>{st.channel_title ?? "(không đọc được tên kênh)"}</strong>
              {st.verified === true && <span className="muted"> · đã xác minh</span>}
              {!st.analytics && (
                <span className="muted">
                  {" "}
                  · chưa có quyền đọc số liệu:{" "}
                  <button className="linklike" onClick={() => void connect()}>
                    kết nối lại
                  </button>
                </span>
              )}
            </span>
            <span className="yt-conn-end">
              {confirmOff ? (
                <>
                  <span className="muted">Ngắt kết nối và thu hồi quyền của app?</span>
                  <button
                    className="danger"
                    onClick={() =>
                      void youtubePost(`/api/youtube/disconnect?profile_id=${profileId}`).then(() => load())
                    }
                  >
                    Ngắt kết nối
                  </button>
                  <button onClick={() => setConfirmOff(false)}>Thôi</button>
                </>
              ) : (
                <button onClick={() => setConfirmOff(true)}>Ngắt kết nối…</button>
              )}
            </span>
          </>
        )}
      </header>

      {!st && <p className="muted">Đang tải…</p>}
      {st && !st.connected && (
        <section className="card yt-setup" aria-labelledby="yt-conn">
          <h2 id="yt-conn">Kết nối kênh</h2>
          <p className="muted">Mỗi hồ sơ gắn một kênh; video của project đăng lên kênh của hồ sơ project đó.</p>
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
              {st.expired_at
                ? `Đăng nhập kênh ${st.channel_title ?? ""} đã hết hạn lúc ${new Date(st.expired_at).toLocaleString("vi-VN")} (Google cho hết hạn sau 7 ngày): số liệu và tự trả lời bình luận đang dừng.`
                : `Chưa kết nối${st.project_id ? ` (project Google: ${st.project_id})` : ""}.`}
              <button className="primary" disabled={st.login_pending} onClick={() => void connect()}>
                {st.login_pending ? "Đang chờ đăng nhập…" : "Kết nối kênh"}
              </button>
            </p>
          )}
        </section>
      )}
      {st?.connected && st.verified === false && (
        <p className="row stats-warn">
          <span>
            Kênh <strong>chưa xác minh số điện thoại</strong>: chưa đặt được ảnh thu nhỏ tự chọn và chưa đăng được video
            dài hơn 15 phút.{" "}
            <a href="https://www.youtube.com/verify" target="_blank" rel="noreferrer">
              Xác minh tại youtube.com/verify
            </a>{" "}
            (bạn tự làm; YouTube có thể mất tới 24 giờ).
          </span>
          <button
            onClick={() =>
              void api
                .GET("/api/youtube/status", {
                  params: { query: { refresh: true, profile_id: profileId ?? undefined } },
                })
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

      <div className="yt-grid">
        <div className="yt-main">
          {st?.connected && profileId && (
            <YouTubeStats key={`s${profileId}`} profileId={profileId} onReconnect={() => void connect()} />
          )}
          <section className="card" aria-labelledby="yt-list">
            <h2 id="yt-list">Video đã gửi từ app</h2>
            {!shown.length && (
              <p className="muted">Chưa có. Trong editor: Xuất video → bản render đã xong → Đăng lên YouTube…</p>
            )}
            {shown.length > 0 && (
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
                  {shown.map((u) => (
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
                        {u.drafted_by === "agent" && u.status === "draft" && (
                          <span className="muted"> (trợ lý soạn)</span>
                        )}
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
        <aside className="yt-side">
          {st?.connected && profileId && <YouTubeComments key={profileId} profileId={profileId} />}
        </aside>
      </div>
      <p className="muted yt-foot">
        Video: app chỉ đăng khi bạn bấm Đăng sau màn Xem lại (trợ lý chỉ soạn nháp). Bình luận: trợ lý chỉ tự trả lời
        khi bạn bật Tự trả lời, theo bộ quy tắc. App không xoá gì trên YouTube.
      </p>
    </div>
  );
}
