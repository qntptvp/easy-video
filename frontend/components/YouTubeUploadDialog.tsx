"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import { api, errorMessage } from "@/lib/api";

import ThumbnailSetter from "./ThumbnailSetter";
import { formatMs } from "@/lib/timeline-math";
import {
  errorText,
  fromLocalInput,
  MAX_UNVERIFIED_MS,
  parseTags,
  PRIVACY_VI,
  studioUrl,
  toLocalInput,
  UPLOAD_STATUS_VI,
  videoUrl,
  youtubePost,
  type Upload,
  type UploadDraft,
  type YouTubeStatus,
} from "@/lib/youtube";

type Props = {
  projectId: string;
  renderJobId: string;
  hasNarration: boolean; // a "Lời đọc" track: suggest declaring synthetic content
  onClose: () => void;
  onError: (msg: string, kind?: "error" | "info") => void;
};

/**
 * Draft → review → upload, for one finished render (docs/youtube-proposal.md §2, §5).
 * Nothing leaves the app until "Đăng lên YouTube" on the review step. The assistant can fill the
 * same draft (tool prepare_upload): "Tải lại" picks its changes up.
 */
export default function YouTubeUploadDialog(p: Props) {
  const [yt, setYt] = useState<YouTubeStatus | null>(null);
  const [up, setUp] = useState<Upload | null>(null);
  const [d, setD] = useState<UploadDraft | null>(null);
  const [tags, setTags] = useState("");
  const [step, setStep] = useState<"edit" | "review">("edit");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const dialog = useRef<HTMLDivElement>(null);

  const take = (u: Upload) => {
    setUp(u);
    setD(u.draft);
    setTags((u.draft.tags ?? []).join(", "));
  };

  const load = useCallback(async () => {
    const [st, list] = await Promise.all([
      api.GET("/api/youtube/status", { params: { query: { project_id: p.projectId } } }),
      api.GET("/api/youtube/uploads", { params: { query: { project_id: p.projectId } } }),
    ]);
    if (st.data) setYt(st.data);
    const mine = (list.data ?? []).find((u) => u.render_job_id === p.renderJobId);
    if (mine) return take(mine);
    const r = await api.POST("/api/youtube/uploads", {
      body: { project_id: p.projectId, render_job_id: p.renderJobId },
    });
    if (r.data) take(r.data);
    else setErr(errorMessage(r.error));
  }, [p.projectId, p.renderJobId]);

  useEffect(() => {
    // loads from the API after mount (setState happens when the answer arrives)
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);
  useEffect(() => {
    dialog.current?.querySelector<HTMLElement>("input, textarea, button")?.focus();
  }, [up?.id]);

  // after approval: follow the upload until it is done
  const sending = up && (up.status === "queued" || up.status === "uploading");
  useEffect(() => {
    if (!sending || !up) return;
    const t = window.setInterval(async () => {
      const { data } = await api.GET("/api/youtube/uploads", { params: { query: { project_id: p.projectId } } });
      const u = data?.find((x) => x.id === up.id);
      if (u) setUp(u);
    }, 2000);
    return () => window.clearInterval(t);
  }, [sending, up, p.projectId]);

  const draft = d ? { ...d, tags: parseTags(tags) } : null;

  async function save(): Promise<Upload | null> {
    if (!up || !draft) return null;
    const r = await api.PATCH("/api/youtube/uploads/{upload_id}", {
      params: { path: { upload_id: up.id } },
      body: { draft },
    });
    if (!r.data) {
      setErr(errorMessage(r.error));
      return null;
    }
    setErr(null);
    take(r.data);
    return r.data;
  }

  async function publish() {
    if (!up) return;
    setBusy(true);
    try {
      const saved = await save();
      if (!saved) return;
      const r = await youtubePost(`/api/youtube/uploads/${up.id}/publish`, { confirm: true });
      if (!r.ok) return setErr(await errorText(r));
      setUp((await r.json()) as Upload);
      p.onError("Đã duyệt: video đang được tải lên YouTube (chạy nền, có thể đóng hộp này).", "info");
    } finally {
      setBusy(false);
    }
  }

  const set = (patch: Partial<UploadDraft>) => setD((x) => (x ? { ...x, ...patch } : x));
  const sent = !!up && up.status !== "draft" && up.status !== "failed";
  const long = (up?.render_duration_ms ?? 0) > MAX_UNVERIFIED_MS;

  return (
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && p.onClose()}>
      <div
        className="modal yt-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="yt-title"
        ref={dialog}
        onKeyDown={(e) => e.key === "Escape" && p.onClose()}
      >
        <div className="modal-head">
          <h2 id="yt-title">Đăng lên YouTube</h2>
          {yt?.channel_title && <span className="muted">kênh {yt.channel_title}</span>}
          <span style={{ flex: 1 }} />
          <button onClick={p.onClose}>Đóng</button>
        </div>

        {yt && !yt.connected && (
          <p className="error">
            Chưa kết nối YouTube. Vào <Link href="/youtube">trang YouTube</Link> để kết nối kênh trước.
          </p>
        )}
        {!up || !d ? (
          <p className="muted">{err ?? "Đang mở bản nháp…"}</p>
        ) : sent ? (
          <div className="yt-sent">
            <p>
              Bản v{up.version} — <strong>{UPLOAD_STATUS_VI[up.status]}</strong>
              {up.approved_at && (
                <span className="muted"> · duyệt lúc {new Date(up.approved_at).toLocaleString("vi-VN")}</span>
              )}
            </p>
            {sending && <p className="muted">Đang tải lên… (chạy nền: đóng hộp này hay tắt editor đều được)</p>}
            {up.video_id && (
              <p className="row">
                <a href={videoUrl(up.video_id)} target="_blank" rel="noreferrer">
                  Xem video
                </a>
                <a href={studioUrl(up.video_id)} target="_blank" rel="noreferrer">
                  Mở trong YouTube Studio
                </a>
              </p>
            )}
            {up.warnings.map((w) => (
              <p key={w} className="error">
                {w}
              </p>
            ))}
            {up.status === "uploaded" && up.video_id && <ThumbnailSetter upload={up} onDone={setUp} />}
            {up.status === "uploaded" && (
              <p className="muted">
                Muốn sửa thông tin hay xoá video thì làm trong YouTube Studio (app không xoá gì trên YouTube).
              </p>
            )}
          </div>
        ) : step === "edit" ? (
          <div className="yt-form">
            <p className="muted">
              Bản v{up.version}
              {up.render_duration_ms ? ` · ${formatMs(up.render_duration_ms)}` : ""} · soạn bởi{" "}
              {up.drafted_by === "agent" ? "trợ lý" : "bạn"} ·{" "}
              <button
                className="link-btn"
                onClick={() => void load()}
                title="Lấy bản nháp mới nhất (ví dụ trợ lý vừa điền)"
              >
                Tải lại
              </button>
            </p>
            {up.status === "failed" && up.error && <p className="error">Lần trước lỗi: {up.error.slice(-300)}</p>}
            {long && (
              <p className="error">
                Video dài hơn 15 phút: kênh chưa xác minh số điện thoại sẽ bị YouTube từ chối. Xác minh tại
                youtube.com/verify trước.
              </p>
            )}
            <label className="yt-field">
              <span>
                Tiêu đề <span className="muted">({d.title.length}/100)</span>
              </span>
              <input value={d.title} maxLength={100} onChange={(e) => set({ title: e.target.value })} />
            </label>
            <label className="yt-field">
              <span>
                Mô tả{" "}
                <span className="muted">
                  ({d.description.length}/5000; chapter dạng &quot;00:00 Mở đầu&quot;, mỗi dòng một mốc)
                </span>
              </span>
              <textarea
                rows={7}
                value={d.description}
                maxLength={5000}
                onChange={(e) => set({ description: e.target.value })}
              />
            </label>
            <label className="yt-field">
              <span>Thẻ (cách nhau bằng dấu phẩy)</span>
              <input value={tags} onChange={(e) => setTags(e.target.value)} placeholder="kinmedai, sashimi, món nhật" />
            </label>
            <div className="yt-grid">
              <label className="yt-field">
                <span>Chế độ</span>
                <select
                  value={d.publish_at ? "private" : d.privacy}
                  disabled={!!d.publish_at}
                  onChange={(e) => set({ privacy: e.target.value as UploadDraft["privacy"] })}
                >
                  {(Object.keys(PRIVACY_VI) as UploadDraft["privacy"][]).map((k) => (
                    <option key={k} value={k}>
                      {PRIVACY_VI[k]}
                    </option>
                  ))}
                </select>
              </label>
              <label className="yt-field">
                <span>Hẹn giờ công khai (để trống: không hẹn)</span>
                <input
                  type="datetime-local"
                  value={toLocalInput(d.publish_at)}
                  onChange={(e) => {
                    const v = fromLocalInput(e.target.value);
                    set(v ? { publish_at: v, privacy: "private" } : { publish_at: null });
                  }}
                />
              </label>
            </div>
            <fieldset className="yt-kids">
              <legend>Video có dành cho trẻ em không? (bắt buộc theo luật COPPA)</legend>
              <label>
                <input
                  type="radio"
                  checked={d.made_for_kids === false}
                  onChange={() => set({ made_for_kids: false })}
                />{" "}
                Không, không dành cho trẻ em
              </label>
              <label>
                <input type="radio" checked={d.made_for_kids === true} onChange={() => set({ made_for_kids: true })} />{" "}
                Có, dành cho trẻ em
              </label>
            </fieldset>
            <label className="row">
              <input
                type="checkbox"
                checked={d.synthetic_media}
                onChange={(e) => set({ synthetic_media: e.target.checked })}
              />
              Có nội dung tổng hợp trông như thật (ví dụ giọng đọc nhân bản)
            </label>
            {p.hasNarration && !d.synthetic_media && (
              <p className="muted">
                Video có track Lời đọc: nếu dùng giọng nhân bản trông như thật, nên đánh dấu ô trên.
              </p>
            )}
            <label className="row">
              <input type="checkbox" checked={d.captions} onChange={(e) => set({ captions: e.target.checked })} />
              Tải kèm phụ đề tiếng Việt (SRT của đúng bản này)
            </label>
            <label className="row">
              Ảnh thu nhỏ: khung hình tại giây
              <input
                type="number"
                min={0}
                step={0.1}
                style={{ width: 80 }}
                value={d.thumbnail_ms === null || d.thumbnail_ms === undefined ? "" : d.thumbnail_ms / 1000}
                onChange={(e) =>
                  set({ thumbnail_ms: e.target.value === "" ? null : Math.round(Number(e.target.value) * 1000) })
                }
                placeholder="tự động"
              />
              <span className="muted">
                (để trống: YouTube tự chọn; ảnh riêng cần kênh đã xác minh số điện thoại tại youtube.com/verify)
              </span>
            </label>
            <p className="muted">
              Muốn trợ lý viết tiêu đề, mô tả và chapter: mở Trợ lý, nhờ &quot;điền bản đăng YouTube&quot;, rồi bấm Tải
              lại.
            </p>
            {err && <p className="error">{err}</p>}
            <div className="row">
              <button onClick={() => void save().then((u) => u && p.onError("Đã lưu bản nháp.", "info"))}>
                Lưu nháp
              </button>
              <span style={{ flex: 1 }} />
              <button
                className="primary"
                disabled={!d.title.trim() || d.made_for_kids === null || d.made_for_kids === undefined}
                onClick={() => void save().then((u) => u && setStep("review"))}
                title="Xem lại đúng những gì sẽ gửi lên YouTube"
              >
                Xem lại để đăng…
              </button>
            </div>
          </div>
        ) : (
          <div className="yt-review">
            <p>Sẽ gửi lên YouTube{yt?.channel_title ? ` (kênh ${yt.channel_title})` : ""}:</p>
            <table className="system-table">
              <tbody>
                <tr>
                  <td>Video</td>
                  <td>
                    bản render v{up.version}
                    {up.render_duration_ms ? `, ${formatMs(up.render_duration_ms)}` : ""}
                  </td>
                </tr>
                <tr>
                  <td>Tiêu đề</td>
                  <td>
                    <strong>{d.title}</strong>
                  </td>
                </tr>
                <tr>
                  <td>Mô tả</td>
                  <td>
                    <pre className="yt-desc">{d.description || "(trống)"}</pre>
                  </td>
                </tr>
                <tr>
                  <td>Thẻ</td>
                  <td>{parseTags(tags).join(", ") || "(không)"}</td>
                </tr>
                <tr>
                  <td>Chế độ</td>
                  <td>
                    {d.publish_at
                      ? `Riêng tư, tự công khai lúc ${new Date(d.publish_at).toLocaleString("vi-VN")}`
                      : PRIVACY_VI[d.privacy]}
                  </td>
                </tr>
                <tr>
                  <td>Trẻ em</td>
                  <td>{d.made_for_kids ? "Dành cho trẻ em" : "Không dành cho trẻ em"}</td>
                </tr>
                <tr>
                  <td>Nội dung tổng hợp</td>
                  <td>{d.synthetic_media ? "Có (đã khai báo)" : "Không"}</td>
                </tr>
                <tr>
                  <td>Phụ đề</td>
                  <td>{d.captions ? "Tải kèm (nếu bản này có phụ đề)" : "Không"}</td>
                </tr>
                <tr>
                  <td>Ảnh thu nhỏ</td>
                  <td>{d.thumbnail_ms != null ? `khung hình tại ${formatMs(d.thumbnail_ms)}` : "YouTube tự chọn"}</td>
                </tr>
              </tbody>
            </table>
            {d.privacy === "public" && !d.publish_at && (
              <p className="error">Video sẽ công khai ngay khi YouTube xử lý xong.</p>
            )}
            {err && <p className="error">{err}</p>}
            <div className="row">
              <button onClick={() => setStep("edit")}>Quay lại sửa</button>
              <span style={{ flex: 1 }} />
              <button className="primary" disabled={busy || !yt?.connected} onClick={() => void publish()}>
                {busy ? "Đang gửi…" : "Đăng lên YouTube"}
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
