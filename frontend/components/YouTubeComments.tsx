"use client";

import { useCallback, useEffect, useState } from "react";

import { API_URL, api, type Schemas } from "@/lib/api";
import { errorText, youtubePost } from "@/lib/youtube";

type Comments = Schemas["CommentsOut"];
type Comment = Schemas["CommentOut"];

const when = (iso: string) =>
  new Date(iso).toLocaleString("vi-VN", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });

function Head({ c }: { c: Comment }) {
  return (
    <div className="muted cm-head">
      <strong>{c.author}</strong> · {when(c.published_at)} ·{" "}
      <a href={`https://www.youtube.com/watch?v=${c.video_id}&lc=${c.id}`} target="_blank" rel="noreferrer">
        {c.video_title ?? c.video_id}
      </a>
    </div>
  );
}

/** Y4: comments of the channel. The switch lets the assistant answer by docs/youtube-comment-rules.md;
 * everything else waits here for the owner (draft, edit, send). */
export default function YouTubeComments({ profileId }: { profileId: string }) {
  const [data, setData] = useState<Comments | null>(null);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [note, setNote] = useState<string | null>(null);
  const [job, setJob] = useState<string | null>(null);

  const load = useCallback(async () => {
    const { data: d } = await api.GET("/api/youtube/comments", {
      params: { query: { limit: 300, profile_id: profileId } },
    });
    if (d) setData(d);
  }, [profileId]);
  useEffect(() => {
    // loads from the API after mount (setState happens when the answer arrives)
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);
  // follow a running fetch / assistant pass
  useEffect(() => {
    if (!job) return;
    const t = window.setInterval(async () => {
      const { data: j } = await api.GET("/api/jobs/{job_id}", { params: { path: { job_id: job } } });
      if (j && (j.status === "succeeded" || j.status === "failed")) {
        setJob(null);
        const r = j.result as { new?: number; assistant?: string | null } | null;
        setNote(
          j.status === "failed"
            ? `Lỗi: ${j.error ?? ""}`
            : `Có ${r?.new ?? 0} bình luận mới.${r?.assistant ? ` Trợ lý: ${r.assistant}` : ""}`,
        );
        void load();
      }
    }, 2000);
    return () => window.clearInterval(t);
  }, [job, load]);

  async function run(assistant: boolean) {
    const r = await youtubePost(`/api/youtube/comments/sync?assistant=${assistant}&profile_id=${profileId}`);
    if (!r.ok) return setNote(await errorText(r));
    setJob(((await r.json()) as { id: string }).id);
    setNote(assistant ? "Đang lấy bình luận và để trợ lý xử lý…" : "Đang lấy bình luận…");
  }

  async function toggle(on: boolean) {
    const r = await fetch(`${API_URL}/api/youtube/comments/settings?profile_id=${profileId}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json", "X-EasyVideo": "youtube" },
      body: JSON.stringify({ auto_reply: on }),
    });
    if (!r.ok) return setNote(await errorText(r));
    void load();
  }

  async function send(c: Comment) {
    const text = (drafts[c.id] ?? c.draft_reply ?? "").trim();
    if (!text) return;
    const r = await youtubePost(`/api/youtube/comments/${c.id}/reply`, { text });
    setNote(r.ok ? "Đã gửi câu trả lời." : await errorText(r));
    void load();
  }

  async function skip(c: Comment) {
    await api.POST("/api/youtube/comments/{comment_id}/skip", { params: { path: { comment_id: c.id } } });
    void load();
  }

  const list = data?.comments ?? [];
  const queued = list.filter((c) => c.status === "queued");
  const fresh = list.filter((c) => c.status === "new");
  const auto = list.filter((c) => c.status === "auto_replied");

  return (
    <section className="card" aria-labelledby="yt-cm">
      <div className="row">
        <h2 id="yt-cm" style={{ marginRight: "auto" }}>
          Bình luận
        </h2>
        <button disabled={!!job} onClick={() => void run(false)}>
          Lấy bình luận mới
        </button>
        <button
          className="primary"
          disabled={!!job || !data?.auto_reply}
          onClick={() => void run(true)}
          title={data?.auto_reply ? "Lấy bình luận mới rồi để trợ lý xử lý theo bộ quy tắc" : "Bật Tự trả lời trước"}
        >
          Để trợ lý xử lý ngay
        </button>
      </div>
      {data && (
        <label className="row cm-switch">
          <input type="checkbox" checked={data.auto_reply} onChange={(e) => void toggle(e.target.checked)} />
          <span>
            <strong>Tự trả lời</strong> theo bộ quy tắc (<code>docs/youtube-comment-rules.md</code>): chỉ lời cảm ơn và
            câu hỏi mà video có câu trả lời; còn lại để ở hàng chờ cho bạn. Hôm nay {data.auto_today}/{data.daily_cap}{" "}
            câu; chỉ bình luận trong {data.max_age_days} ngày. Bật thì app tự xử lý 30 phút một lần.
          </span>
        </label>
      )}
      {note && <p className="muted">{note}</p>}

      <h3 className="cm-title">Chờ bạn ({queued.length})</h3>
      {!queued.length && <p className="muted">Không có.</p>}
      {queued.map((c) => (
        <div key={c.id} className="cm-item">
          <Head c={c} />
          <div className="cm-text">{c.text}</div>
          {c.reason && <div className="muted">Vì sao để bạn: {c.reason}</div>}
          <textarea
            rows={2}
            maxLength={500}
            value={drafts[c.id] ?? c.draft_reply ?? ""}
            onChange={(e) => setDrafts((d) => ({ ...d, [c.id]: e.target.value }))}
            placeholder="Câu trả lời của bạn…"
            aria-label={`Trả lời ${c.author}`}
          />
          <div className="row">
            <button
              className="primary"
              disabled={!(drafts[c.id] ?? c.draft_reply ?? "").trim()}
              onClick={() => void send(c)}
            >
              Gửi
            </button>
            <button onClick={() => void skip(c)}>Bỏ qua</button>
          </div>
        </div>
      ))}

      <h3 className="cm-title">Mới, chưa xử lý ({fresh.length})</h3>
      {fresh.slice(0, 50).map((c) => (
        <div key={c.id} className="cm-item">
          <Head c={c} />
          <div className="cm-text">{c.text}</div>
          <div className="row">
            <textarea
              rows={1}
              maxLength={500}
              value={drafts[c.id] ?? ""}
              onChange={(e) => setDrafts((d) => ({ ...d, [c.id]: e.target.value }))}
              placeholder="Tự trả lời…"
              aria-label={`Trả lời ${c.author}`}
              style={{ flex: 1 }}
            />
            <button disabled={!(drafts[c.id] ?? "").trim()} onClick={() => void send(c)}>
              Gửi
            </button>
            <button onClick={() => void skip(c)}>Bỏ qua</button>
          </div>
        </div>
      ))}

      <h3 className="cm-title">Trợ lý đã trả lời ({auto.length})</h3>
      {auto.slice(0, 50).map((c) => (
        <div key={c.id} className="cm-item">
          <Head c={c} />
          <div className="cm-text">{c.text}</div>
          <div className="cm-reply">↳ {c.reply_text}</div>
          {c.evidence && <div className="muted">Căn cứ: {c.evidence}</div>}
        </div>
      ))}
    </section>
  );
}
