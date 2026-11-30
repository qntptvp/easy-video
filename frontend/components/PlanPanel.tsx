"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { api, errorMessage, type Schemas } from "@/lib/api";
import {
  clockMs,
  parseClock,
  PLAN_STATUS_VI,
  publishable,
  shiftWeek,
  slotLabel,
  weekLabel,
  type PlanItem,
  type PlanWeek,
} from "@/lib/plan";
import type { Profile } from "@/lib/profiles";
import { errorText, studioUrl, videoUrl, youtubePost } from "@/lib/youtube";

type LibFile = { asset_id: string; name: string; duration_ms: number; has_transcript: boolean };

/** "Kế hoạch" page (G2/G3, level B): the assistant proposes a week of Shorts and ideas, the
 * owner approves, the app builds each Short, the owner watches it and publishes. */
export default function PlanPanel() {
  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [profileId, setProfileId] = useState<string | null>(null);
  const [week, setWeek] = useState<string | null>(null);
  const [data, setData] = useState<PlanWeek | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [confirmPublish, setConfirmPublish] = useState(false);
  const [adding, setAdding] = useState(false);

  const load = useCallback(async () => {
    const query = { profile_id: profileId ?? undefined, week: week ?? undefined };
    const { data: d, error } = await api.GET("/api/plan", { params: { query } });
    if (!d) return setNote(errorMessage(error));
    setData(d);
    setProfileId((v) => v ?? d.profile_id);
    setWeek((v) => v ?? d.week_start);
  }, [profileId, week]);
  useEffect(() => {
    // loads from the API after mount (setState happens when the answer arrives)
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);
  useEffect(() => {
    void api.GET("/api/profiles").then(({ data: d }) => d && setProfiles(d));
  }, []);
  // while the assistant plans or Shorts are being built: refresh
  const busy =
    data?.job?.status === "queued" ||
    data?.job?.status === "running" ||
    !!data?.items.some((i) => ["building", "rendering"].includes(i.status) || i.upload_status === "queued");
  useEffect(() => {
    if (!busy) return;
    const t = window.setInterval(() => void load(), 3000);
    return () => window.clearInterval(t);
  }, [busy, load]);

  const q = { profile_id: profileId ?? undefined, week: week ?? undefined };
  async function call(p: Promise<{ error?: unknown; response: Response }>) {
    const r = await p;
    if (!r.response.ok) setNote(errorMessage(r.error));
    else setNote(null);
    void load();
  }
  const patch = (i: PlanItem, body: Omit<Schemas["PlanItemUpdate"], "clear_publish_at">) =>
    call(
      api.PATCH("/api/plan/items/{item_id}", {
        params: { path: { item_id: i.id } },
        body: { clear_publish_at: false, ...body },
      }),
    );

  async function publish(items: PlanItem[]) {
    const r = await youtubePost("/api/plan/publish", { item_ids: items.map((i) => i.id), confirm: true });
    setConfirmPublish(false);
    setNote(r.ok ? `Đã gửi ${items.length} video vào hàng đợi tải lên.` : await errorText(r));
    void load();
  }

  if (!data) return <p className="muted">{note ?? "Đang mở…"}</p>;
  const shorts = data.items.filter((i) => i.kind === "short");
  const videos = data.items.filter((i) => i.kind === "video");
  const improve = data.items.filter((i) => i.kind === "improve");
  const proposed = data.items.filter((i) => i.status === "proposed").length;
  const ready = publishable(shorts);
  const prof = profiles.find((p) => p.id === profileId);
  const planning = data.job?.status === "queued" || data.job?.status === "running";

  return (
    <div className="list">
      <section className="card" aria-labelledby="plan-head">
        <div className="row">
          <h2 id="plan-head" style={{ marginRight: "auto" }}>
            Kế hoạch tuần
          </h2>
          {profiles.length > 1 && (
            <select
              aria-label="Hồ sơ kênh"
              value={profileId ?? ""}
              onChange={(e) => {
                setProfileId(e.target.value);
                setData(null);
              }}
            >
              {profiles.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          )}
          <button aria-label="Tuần trước" title="Tuần trước" onClick={() => setWeek(shiftWeek(data.week_start, -1))}>
            ‹
          </button>
          <strong className="num">{weekLabel(data.week_start)}</strong>
          <button aria-label="Tuần sau" title="Tuần sau" onClick={() => setWeek(shiftWeek(data.week_start, 1))}>
            ›
          </button>
        </div>
        <p className="muted">
          Nhịp: 1 video dài (gợi ý {slotLabel(data.long_video_slot)}) và 3–4 Short mỗi tuần (
          <code>docs/channel-growth.md</code>). Trợ lý chỉ đề xuất; Short bạn duyệt sẽ được app tự dựng thành bản nháp
          có hẹn giờ; bạn xem rồi mới bấm Đăng.
        </p>
        <div className="row">
          <button
            className="primary"
            disabled={planning}
            onClick={() => void call(api.POST("/api/plan/run", { params: { query: q } }))}
          >
            {planning ? "Trợ lý đang lên kế hoạch…" : "Lên kế hoạch tuần"}
          </button>
          <button
            disabled={!proposed}
            onClick={() => void call(api.POST("/api/plan/approve", { params: { query: q } }))}
          >
            Duyệt tất cả đề xuất ({proposed})
          </button>
          <span style={{ flex: 1 }} />
          {prof && (
            <label className="row">
              <input
                type="checkbox"
                checked={data.planner_weekly}
                onChange={(e) =>
                  void call(
                    api.PATCH("/api/profiles/{profile_id}", {
                      params: { path: { profile_id: prof.id } },
                      body: { planner_weekly: e.target.checked },
                    }),
                  )
                }
              />
              Tự lên kế hoạch tối Chủ nhật
            </label>
          )}
        </div>
        {data.job?.status === "failed" && <p className="error">Lần lên kế hoạch gần nhất lỗi: {data.job.error}</p>}
        {data.job?.status === "succeeded" && (data.job.result as { assistant?: string } | null)?.assistant && (
          <p className="muted">Trợ lý: {(data.job.result as { assistant: string }).assistant}</p>
        )}
        {note && <p className="error">{note}</p>}
      </section>

      <section className="card" aria-labelledby="plan-shorts">
        <div className="row">
          <h2 id="plan-shorts" style={{ marginRight: "auto" }}>
            Short ({shorts.filter((s) => s.status !== "rejected").length})
          </h2>
          <span className="muted">Khung giờ trống: {data.free_short_slots.map(slotLabel).join(" · ") || "hết"}</span>
          <button onClick={() => setAdding((v) => !v)}>{adding ? "Thôi" : "Thêm Short…"}</button>
        </div>
        {adding && (
          <AddShort
            profileId={data.profile_id}
            weekStart={data.week_start}
            slots={data.free_short_slots}
            onDone={(msg) => {
              setNote(msg);
              if (!msg) setAdding(false);
              void load();
            }}
          />
        )}
        {!shorts.length && <p className="muted">Chưa có. Bấm Lên kế hoạch tuần, hoặc Thêm Short.</p>}
        {shorts.map((i) => (
          <article key={i.id} className={`plan-item plan-${i.status}`}>
            <div className="row">
              <strong style={{ marginRight: "auto" }}>{i.title}</strong>
              <span className="plan-status">{PLAN_STATUS_VI[i.status]}</span>
            </div>
            <div className="muted">
              {i.source_name ?? "nguồn đã xoá"} · {clockMs(i.start_ms)}–{clockMs(i.end_ms)} (
              {Math.round(((i.end_ms ?? 0) - (i.start_ms ?? 0)) / 1000)} giây)
              {i.publish_at ? ` · đăng ${slotLabel(i.publish_at)}` : " · chưa hẹn giờ"}
              {i.created_by === "agent" ? " · trợ lý đề xuất" : ""}
            </div>
            {i.reason && <p className="plan-reason">{i.reason}</p>}
            {i.evidence && <p className="muted">Căn cứ: {i.evidence}</p>}
            {i.error && <p className="error">{i.error}</p>}
            {Array.isArray(i.result.notes) && i.result.notes.length > 0 && (
              <p className="muted">Khi dựng: {(i.result.notes as string[]).join("; ")}.</p>
            )}
            {i.status === "built" && (i.upload_problems ?? []).length > 0 && (
              <p className="error">
                Bản nháp đăng còn thiếu: {(i.upload_problems ?? []).join("; ")} (sửa trong project Short → Xuất video).
              </p>
            )}
            <div className="row">
              {i.status === "proposed" && (
                <>
                  <button className="primary" onClick={() => void patch(i, { status: "approved" })}>
                    Duyệt
                  </button>
                  <button onClick={() => void patch(i, { status: "rejected" })}>Bỏ</button>
                  {data.free_short_slots.length > 0 && (
                    <select
                      aria-label="Giờ đăng"
                      value=""
                      onChange={(e) => e.target.value && void patch(i, { publish_at: e.target.value })}
                    >
                      <option value="">Đổi giờ đăng…</option>
                      {data.free_short_slots.map((s) => (
                        <option key={s} value={s}>
                          {slotLabel(s)}
                        </option>
                      ))}
                    </select>
                  )}
                </>
              )}
              {i.status === "rejected" && (
                <button onClick={() => void patch(i, { status: "proposed" })}>Khôi phục</button>
              )}
              {i.status === "failed" && (
                <button
                  onClick={() =>
                    void call(api.POST("/api/plan/items/{item_id}/build", { params: { path: { item_id: i.id } } }))
                  }
                >
                  Dựng lại
                </button>
              )}
              {(i.status === "built" || i.status === "failed") && typeof i.result.short_project_id === "string" && (
                <button
                  onClick={() =>
                    void call(api.POST("/api/plan/items/{item_id}/rerender", { params: { path: { item_id: i.id } } }))
                  }
                  title="Sau khi sửa Short trong editor: render phiên bản mới nhất và gắn vào đúng bản nháp đăng này"
                >
                  Render lại
                </button>
              )}
              {typeof i.result.short_project_id === "string" && (
                <Link href={`/projects/${i.result.short_project_id}`}>Mở project Short</Link>
              )}
              {i.status === "built" && (
                <label className="row">
                  <input
                    type="checkbox"
                    checked={i.reviewed}
                    onChange={(e) => void patch(i, { reviewed: e.target.checked })}
                  />
                  Đã xem, đăng được
                </label>
              )}
              {typeof i.result.video_id === "string" && (
                <a href={videoUrl(i.result.video_id)} target="_blank" rel="noreferrer">
                  Xem trên YouTube
                </a>
              )}
            </div>
          </article>
        ))}
        {shorts.some((i) => i.status === "built") && (
          <div className="row plan-publish">
            {confirmPublish ? (
              <>
                <span>
                  Sẽ tải lên {ready.length} video, mỗi video công khai đúng giờ hẹn:{" "}
                  {ready.map((i) => `“${i.title}” (${i.publish_at ? slotLabel(i.publish_at) : "ngay"})`).join(", ")}
                </span>
                <button className="primary" onClick={() => void publish(ready)}>
                  Đăng {ready.length} video
                </button>
                <button onClick={() => setConfirmPublish(false)}>Thôi</button>
              </>
            ) : (
              <button className="primary" disabled={!ready.length} onClick={() => setConfirmPublish(true)}>
                Đăng các Short đã xem ({ready.length})…
              </button>
            )}
          </div>
        )}
      </section>

      <section className="card" aria-labelledby="plan-videos">
        <h2 id="plan-videos">Video dài tiếp theo</h2>
        {!videos.length && <p className="muted">Chưa có gợi ý.</p>}
        {videos.map((i) => (
          <article key={i.id} className={`plan-item plan-${i.status}`}>
            <div className="row">
              <strong style={{ marginRight: "auto" }}>{i.title}</strong>
              <span className="plan-status">{i.status === "approved" ? "sẽ làm" : PLAN_STATUS_VI[i.status]}</span>
            </div>
            {i.reason && <p className="plan-reason">{i.reason}</p>}
            {i.evidence && <p className="muted">Cảnh cần quay: {i.evidence}</p>}
            {i.status === "proposed" && (
              <div className="row">
                <button onClick={() => void patch(i, { status: "approved" })}>Sẽ làm</button>
                <button onClick={() => void patch(i, { status: "rejected" })}>Bỏ</button>
              </div>
            )}
          </article>
        ))}
      </section>

      {improve.length > 0 && (
        <section className="card" aria-labelledby="plan-improve">
          <h2 id="plan-improve">Gợi ý sửa video đã đăng</h2>
          {improve.map((i) => (
            <article key={i.id} className={`plan-item plan-${i.status}`}>
              <strong>{i.title}</strong>
              {i.reason && <p className="plan-reason">{i.reason}</p>}
              <div className="row">
                {i.video_id && (
                  <a href={studioUrl(i.video_id)} target="_blank" rel="noreferrer">
                    Sửa trong Studio
                  </a>
                )}
                {i.status === "proposed" && (
                  <>
                    <button onClick={() => void patch(i, { status: "approved" })}>Đã làm</button>
                    <button onClick={() => void patch(i, { status: "rejected" })}>Bỏ</button>
                  </>
                )}
              </div>
            </article>
          ))}
        </section>
      )}
    </div>
  );
}

/** The owner adds a Short by hand (§4.2: nothing only the assistant can do): approved at once. */
function AddShort({
  profileId,
  weekStart,
  slots,
  onDone,
}: {
  profileId: string;
  weekStart: string;
  slots: string[];
  onDone: (error: string | null) => void;
}) {
  const [files, setFiles] = useState<LibFile[]>([]);
  const [assetId, setAssetId] = useState("");
  const [from, setFrom] = useState("0:00");
  const [to, setTo] = useState("0:30");
  const [title, setTitle] = useState("");
  const [slot, setSlot] = useState(slots[0] ?? "");
  useEffect(() => {
    void api
      .GET("/api/plan/library", { params: { query: { profile_id: profileId } } })
      .then(({ data }) => data && setFiles(data as unknown as LibFile[]));
  }, [profileId]);
  const start = parseClock(from);
  const end = parseClock(to);
  const ok = !!assetId && start != null && end != null && end > start && !!title.trim();

  async function add(e: React.FormEvent) {
    e.preventDefault();
    if (!ok) return;
    const { error, response } = await api.POST("/api/plan/items", {
      body: {
        profile_id: profileId,
        week_start: weekStart,
        kind: "short",
        title: title.trim(),
        reason: "",
        asset_id: assetId,
        start_ms: start,
        end_ms: end,
        publish_at: slot || null,
        draft: { title: title.trim().slice(0, 100), description: "", tags: [] },
      },
    });
    onDone(response.ok ? null : errorMessage(error));
  }

  return (
    <form className="plan-add row" onSubmit={add}>
      <select aria-label="File trong thư viện" value={assetId} onChange={(e) => setAssetId(e.target.value)}>
        <option value="">Chọn file…</option>
        {files.map((f) => (
          <option key={f.asset_id} value={f.asset_id}>
            {f.name} ({clockMs(f.duration_ms)})
          </option>
        ))}
      </select>
      <input aria-label="Từ" value={from} onChange={(e) => setFrom(e.target.value)} size={6} className="num" />
      –
      <input aria-label="Đến" value={to} onChange={(e) => setTo(e.target.value)} size={6} className="num" />
      <input
        aria-label="Tiêu đề"
        placeholder="Tiêu đề Short"
        value={title}
        onChange={(e) => setTitle(e.target.value)}
        maxLength={100}
        style={{ flex: 1 }}
      />
      <select aria-label="Giờ đăng" value={slot} onChange={(e) => setSlot(e.target.value)}>
        <option value="">Chưa hẹn giờ</option>
        {slots.map((s) => (
          <option key={s} value={s}>
            {slotLabel(s)}
          </option>
        ))}
      </select>
      <button className="primary" disabled={!ok}>
        Thêm và dựng
      </button>
    </form>
  );
}
