"use client";

import { useCallback, useEffect, useState } from "react";

import { api, errorMessage } from "@/lib/api";
import { clock, trafficLabel, warnings, type ChannelStats } from "@/lib/stats";
import { studioUrl, videoUrl } from "@/lib/youtube";

const PRIVACY: Record<string, string> = { public: "Công khai", unlisted: "Không công khai", private: "Riêng tư" };
const nf = new Intl.NumberFormat("vi-VN");
const LOW_SHORT = "Short dưới 60% đã xem: mở đầu chưa hút hoặc Short quá dài (chiến lược §6)";
/** A Short (this channel keeps them under a minute) watched less than 60% on average. */
const lowShort = (durationS: number, pct: number | undefined) => durationS <= 60 && pct != null && pct > 0 && pct < 60;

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
  const subs = (t.subs_gained ?? 0) - (t.subs_lost ?? 0);
  // the channel's current totals (Data API), as YouTube Studio shows them
  const ch = st?.channel
    ? { subscribers: Number(st.channel.subscribers ?? 0), hidden: Boolean(st.channel.hidden_subscribers) }
    : null;

  return (
    <section className="card yt-stats" aria-labelledby="yt-stats">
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
          <div className="kpis">
            {ch && (
              <div className="kpi">
                <span className="kpi-label">Người đăng ký</span>
                <strong className="kpi-value num">{ch.hidden ? "ẩn" : nf.format(ch.subscribers)}</strong>
                <span className="kpi-sub">
                  hiện tại
                  {st.analytics_ok && ` · ${subs >= 0 ? "+" : ""}${nf.format(subs)} trong ${st.period_days} ngày`}
                </span>
              </div>
            )}
            {st.analytics_ok && (
              <>
                <div className="kpi">
                  <span className="kpi-label">Lượt xem</span>
                  <strong className="kpi-value num">{nf.format(t.views ?? 0)}</strong>
                  <span className="kpi-sub" title="YouTube Analytics chậm khoảng 2 ngày">
                    {st.period_days} ngày, chậm khoảng 2 ngày
                  </span>
                </div>
                <div className="kpi">
                  <span className="kpi-label">Giờ xem</span>
                  <strong className="kpi-value num">{nf.format(Math.round((t.minutes ?? 0) / 6) / 10)}</strong>
                  <span className="kpi-sub" title="YouTube Analytics chậm khoảng 2 ngày">
                    {st.period_days} ngày, chậm khoảng 2 ngày
                  </span>
                </div>
                {!ch && (
                  <div className="kpi">
                    <span className="kpi-label">Người đăng ký</span>
                    <strong className="kpi-value num">
                      {subs >= 0 ? "+" : ""}
                      {nf.format(subs)}
                    </strong>
                    <span className="kpi-sub" title="YouTube Analytics chậm khoảng 2 ngày">
                      chậm khoảng 2 ngày
                    </span>
                  </div>
                )}
              </>
            )}
            {trafficTotal > 0 && (
              <div className="kpi kpi-wide">
                <span className="kpi-label">Người xem đến từ</span>
                <span className="kpi-list">
                  {traffic.slice(0, 4).map((x) => (
                    <span key={String(x.source)}>
                      {trafficLabel(String(x.source))}{" "}
                      <strong className="num">{Math.round((100 * Number(x.views)) / trafficTotal)}%</strong>
                    </span>
                  ))}
                </span>
              </div>
            )}
          </div>
          {st.videos.length === 0 ? (
            <p className="muted">Kênh chưa có video.</p>
          ) : (
            <div className="yt-table">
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
                        <td
                          className={`num${lowShort(v.duration_s, a?.avg_view_pct) ? " warn-cell" : ""}`}
                          title={lowShort(v.duration_s, a?.avg_view_pct) ? LOW_SHORT : undefined}
                        >
                          {a?.avg_view_s ? `${clock(a.avg_view_s)} (${a.avg_view_pct ?? 0}%)` : "–"}
                        </td>
                        <td className="num">{nf.format(v.likes)}</td>
                        <td className="num">{nf.format(v.comments)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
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
