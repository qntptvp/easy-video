"use client";

import { useCallback, useEffect, useState } from "react";

import { api, errorMessage } from "@/lib/api";
import { clock, trafficLabel, warnings, type ChannelStats } from "@/lib/stats";
import { studioUrl, videoUrl } from "@/lib/youtube";

const PRIVACY: Record<string, string> = { public: "Công khai", unlisted: "Không công khai", private: "Riêng tư" };
const nf = new Intl.NumberFormat("vi-VN");

/** "Số liệu" on the YouTube page (G1): the stored numbers of one profile's channel. */
export default function YouTubeStats({ profileId, onReconnect }: { profileId: string; onReconnect: () => void }) {
  const [st, setSt] = useState<ChannelStats | null>(null);
  const [job, setJob] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  const load = useCallback(async () => {
    const { data } = await api.GET("/api/youtube/stats", { params: { query: { profile_id: profileId } } });
    if (data) setSt(data);
  }, [profileId]);
  useEffect(() => {
    // loads from the API after mount (setState happens when the answer arrives)
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);
  useEffect(() => {
    if (!job) return;
    const t = window.setInterval(async () => {
      const { data: j } = await api.GET("/api/jobs/{job_id}", { params: { path: { job_id: job } } });
      if (j && (j.status === "succeeded" || j.status === "failed")) {
        setJob(null);
        setNote(j.status === "failed" ? `Lỗi: ${j.error ?? ""}` : null);
        void load();
      }
    }, 2000);
    return () => window.clearInterval(t);
  }, [job, load]);

  async function refresh() {
    const r = await api.POST("/api/youtube/stats/sync", { params: { query: { profile_id: profileId } } });
    if (r.data) setJob(r.data.id);
    else setNote(errorMessage(r.error));
  }

  const warn = st ? warnings(st) : [];
  const t = st?.totals ?? {};
  const traffic = st?.traffic ?? [];
  const trafficTotal = traffic.reduce((n, x) => n + Number(x.views ?? 0), 0);

  return (
    <section className="card" aria-labelledby="yt-stats">
      <div className="row">
        <h2 id="yt-stats" style={{ marginRight: "auto" }}>
          Số liệu
        </h2>
        {st?.fetched_at && <span className="muted">cập nhật {new Date(st.fetched_at).toLocaleString("vi-VN")}</span>}
        <button disabled={!!job} onClick={() => void refresh()}>
          {job ? "Đang đọc số liệu…" : "Đọc lại"}
        </button>
      </div>
      {!st ? (
        <p className="muted">…</p>
      ) : !st.fetched_at ? (
        <p className="muted">Chưa đọc số liệu lần nào. Bấm Đọc lại (app cũng tự đọc mỗi ngày).</p>
      ) : (
        <>
          {st.error && (
            <p className="row">
              <span className="error">{st.error}</span>
              {!st.analytics_ok && st.error.includes("Kết nối lại") && (
                <button onClick={onReconnect}>Kết nối lại</button>
              )}
            </p>
          )}
          {warn.map((w) => (
            <p key={w} className="stats-warn">
              {w}
            </p>
          ))}
          {st.analytics_ok && (
            <p>
              {st.period_days} ngày qua: <strong className="num">{nf.format(t.views ?? 0)}</strong> lượt xem ·{" "}
              <strong className="num">{nf.format(Math.round((t.minutes ?? 0) / 6) / 10)}</strong> giờ xem ·{" "}
              <strong className="num">
                {(t.subs_gained ?? 0) - (t.subs_lost ?? 0) >= 0 ? "+" : ""}
                {nf.format((t.subs_gained ?? 0) - (t.subs_lost ?? 0))}
              </strong>{" "}
              người đăng ký
              <span className="muted"> (YouTube Analytics chậm khoảng 2 ngày)</span>
            </p>
          )}
          {trafficTotal > 0 && (
            <p className="muted">
              Người xem đến từ:{" "}
              {traffic
                .slice(0, 5)
                .map((x) => `${trafficLabel(String(x.source))} ${Math.round((100 * Number(x.views)) / trafficTotal)}%`)
                .join(" · ")}
            </p>
          )}
          {st.videos.length === 0 ? (
            <p className="muted">Kênh chưa có video.</p>
          ) : (
            <table className="agent-table">
              <thead>
                <tr>
                  <th>Video</th>
                  <th>Chế độ</th>
                  <th className="num">Lượt xem</th>
                  <th className="num" title={`${st.period_days} ngày qua`}>
                    Xem trung bình
                  </th>
                  <th className="num">Thích</th>
                  <th className="num">Bình luận</th>
                </tr>
              </thead>
              <tbody>
                {st.videos.map((v) => {
                  const a = v.analytics as { avg_view_s?: number; avg_view_pct?: number } | null;
                  return (
                    <tr key={v.id}>
                      <td>
                        <a href={videoUrl(v.id)} target="_blank" rel="noreferrer">
                          {v.title}
                        </a>
                        <span className="muted">
                          {" "}
                          · {clock(v.duration_s)} ·{" "}
                          <a href={studioUrl(v.id)} target="_blank" rel="noreferrer">
                            Studio
                          </a>
                        </span>
                      </td>
                      <td className={v.privacy === "private" && !v.publish_at ? "error" : ""}>
                        {v.publish_at
                          ? `hẹn ${new Date(v.publish_at).toLocaleString("vi-VN")}`
                          : (PRIVACY[v.privacy] ?? v.privacy)}
                      </td>
                      <td className="num">{nf.format(v.views)}</td>
                      <td className="num">
                        {a?.avg_view_s ? `${clock(a.avg_view_s)} (${a.avg_view_pct ?? 0}%)` : "–"}
                      </td>
                      <td className="num">{nf.format(v.likes)}</td>
                      <td className="num">{nf.format(v.comments)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
          <p className="muted">
            Số lượt hiển thị và tỉ lệ nhấp vào ảnh thu nhỏ không có trong API của YouTube: xem trong Studio, mục Số liệu
            phân tích.
          </p>
        </>
      )}
      {note && <p className="error">{note}</p>}
    </section>
  );
}
