"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { api, errorMessage, type Schemas } from "@/lib/api";
import type { Profile, ProfileIn, ProfilesMeta } from "@/lib/profiles";

import ProfileForm from "./ProfileForm";
import SystemPanel from "./SystemPanel";

const STEPS = [
  { key: "system", title: "Kiểm tra máy" },
  { key: "channel", title: "Kênh của bạn" },
  { key: "language", title: "Ngôn ngữ" },
  { key: "voice", title: "Giọng văn" },
  { key: "platform", title: "Nền tảng đăng" },
  { key: "glossary", title: "Từ điển" },
  { key: "comments", title: "Bình luận" },
  { key: "done", title: "Xong" },
] as const;

/** First-run setup (P4): fills the default channel profile step by step. No AI involved, so it
 * works without Claude (CLAUDE.md §4.5). Every step can be changed later on the "Hồ sơ" page. */
export default function SetupWizard() {
  const router = useRouter();
  const [meta, setMeta] = useState<ProfilesMeta | null>(null);
  const [profile, setProfile] = useState<Profile | null>(null);
  const [draft, setDraft] = useState<ProfileIn>({});
  const [voices, setVoices] = useState<Schemas["VoiceOut"][]>([]);
  const [glossary, setGlossary] = useState("");
  const [step, setStep] = useState(0);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    void (async () => {
      const m = await api.GET("/api/profiles/meta");
      if (!m.data) return setErr(errorMessage(m.error));
      setMeta(m.data);
      const [p, v, g] = await Promise.all([
        api.GET("/api/profiles/{profile_id}", { params: { path: { profile_id: m.data.default_profile_id } } }),
        api.GET("/api/voices"),
        api.GET("/api/glossary", { params: { query: { profile_id: m.data.default_profile_id } } }),
      ]);
      if (p.data) setProfile(p.data);
      if (v.data) setVoices(v.data);
      if (g.data) setGlossary(g.data.saved ? g.data.text : "");
    })();
  }, []);

  const key = STEPS[step].key;
  const value = profile ? { ...profile, ...draft } : null;

  async function next() {
    if (!profile) return;
    setErr(null);
    if (Object.keys(draft).length) {
      const r = await api.PATCH("/api/profiles/{profile_id}", {
        params: { path: { profile_id: profile.id } },
        body: draft,
      });
      if (!r.data) return setErr(errorMessage(r.error));
      setProfile(r.data);
      setDraft({});
    }
    if (key === "glossary" && glossary.trim()) {
      const r = await api.PUT("/api/glossary", {
        params: { query: { profile_id: profile.id } },
        body: { text: glossary },
      });
      if (!r.data) return setErr("Từ điển có dòng chưa đúng: " + errorMessage(r.error));
    }
    setStep((s) => Math.min(s + 1, STEPS.length - 1));
  }

  async function finish(toProject: boolean) {
    if (!profile) return;
    await api.PATCH("/api/profiles/{profile_id}", {
      params: { path: { profile_id: profile.id } },
      body: { setup_done: true },
    });
    router.push(toProject ? "/?new=1" : "/");
  }

  if (!meta || !value) return <p className="muted">{err ?? "Đang mở…"}</p>;
  const formValue = { ...value, extra_languages: value.extra_languages ?? [] } as Parameters<
    typeof ProfileForm
  >[0]["value"];

  return (
    <div className="wizard card">
      <ol className="wizard-steps" aria-label="Các bước">
        {STEPS.map((s, i) => (
          <li key={s.key} aria-current={i === step ? "step" : undefined} className={i < step ? "done" : ""}>
            {i + 1}. {s.title}
          </li>
        ))}
      </ol>
      <h2>{STEPS[step].title}</h2>

      {key === "system" && (
        <>
          <p className="muted">
            Các phần cần chạy để dựng video. Mục đỏ không chặn việc thiết lập; sửa sau ở trang Hệ thống. Giọng đọc và
            Claude Code là tuỳ chọn.
          </p>
          <SystemPanel />
        </>
      )}
      {key === "channel" && (
        <ProfileForm
          value={formValue}
          onChange={(p) => setDraft((d) => ({ ...d, ...p }))}
          meta={meta}
          voices={voices}
          sections={["channel"]}
        />
      )}
      {key === "language" && (
        <ProfileForm
          value={formValue}
          onChange={(p) => setDraft((d) => ({ ...d, ...p }))}
          meta={meta}
          voices={voices}
          sections={["language"]}
        />
      )}
      {key === "voice" && (
        <ProfileForm
          value={formValue}
          onChange={(p) => setDraft((d) => ({ ...d, ...p }))}
          meta={meta}
          voices={voices}
          sections={["voice"]}
        />
      )}
      {key === "platform" && (
        <>
          <p>
            Hiện app đăng được lên <strong>YouTube</strong> (mỗi hồ sơ gắn một kênh). Kết nối ngay ở{" "}
            <Link href="/youtube" target="_blank">
              trang YouTube
            </Link>{" "}
            (mở tab mới), hoặc để sau. Hướng dẫn tạo project Google: <code>docs/youtube-setup.md</code>.
          </p>
          <ProfileForm
            value={formValue}
            onChange={(p) => setDraft((d) => ({ ...d, ...p }))}
            meta={meta}
            voices={voices}
            sections={["youtube"]}
          />
        </>
      )}
      {key === "glossary" && (
        <>
          <p className="muted">
            Mỗi dòng một từ Whisper hay nghe nhầm (tên riêng, thuật ngữ), hoặc luật sửa <code>sai =&gt; đúng</code>,
            hoặc cách đọc cho giọng đọc <code>chữ ~&gt; cách đọc</code>. Để trống được.
          </p>
          <textarea
            rows={8}
            value={glossary}
            onChange={(e) => setGlossary(e.target.value)}
            className="pf-rules"
            aria-label="Từ điển của kênh"
          />
        </>
      )}
      {key === "comments" && (
        <>
          <p className="muted">
            Bộ quy tắc trợ lý theo khi trả lời bình luận. Tự trả lời vẫn <strong>tắt</strong> cho tới khi bạn bật ở
            trang YouTube.
          </p>
          <ProfileForm
            value={formValue}
            onChange={(p) => setDraft((d) => ({ ...d, ...p }))}
            meta={meta}
            voices={voices}
            sections={["comments"]}
          />
        </>
      )}
      {key === "done" && (
        <>
          <p>
            Hồ sơ <strong>{value.name}</strong> đã sẵn sàng. Mọi thứ sửa được ở trang{" "}
            <Link href="/profiles">Hồ sơ</Link>; thêm kênh khác bằng &quot;Hồ sơ mới&quot;.
          </p>
          <div className="row">
            <button onClick={() => void finish(false)}>Về trang project</button>
            <button className="primary" onClick={() => void finish(true)}>
              Tạo project đầu tiên
            </button>
          </div>
        </>
      )}

      {err && <p className="error">{err}</p>}
      {key !== "done" && (
        <div className="row wizard-nav">
          <button disabled={step === 0} onClick={() => setStep((s) => Math.max(0, s - 1))}>
            Quay lại
          </button>
          <span style={{ flex: 1 }} />
          {["voice", "platform", "glossary", "comments"].includes(key) && (
            <button onClick={() => setStep((s) => s + 1)} title="Giữ mặc định, làm sau">
              Bỏ qua
            </button>
          )}
          <button
            className="primary"
            disabled={key === "channel" && !(value.name ?? "").trim()}
            onClick={() => void next()}
          >
            Tiếp
          </button>
        </div>
      )}
    </div>
  );
}
