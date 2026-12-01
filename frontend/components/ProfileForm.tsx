"use client";

import type { Schemas } from "@/lib/api";
import { sampleSentence, type ProfileIn, type ProfilesMeta } from "@/lib/profiles";

type Voice = Schemas["VoiceOut"];

/** Every field of a channel profile; used by the "Hồ sơ" page and the setup wizard. */
/** The form's sections, in order: their fieldset ids are `pf-<key>` (the Hồ sơ page's contents). */
export const PROFILE_SECTIONS = [
  { key: "channel", label: "Kênh" },
  { key: "language", label: "Ngôn ngữ" },
  { key: "voice", label: "Giọng văn" },
  { key: "youtube", label: "Đăng YouTube" },
  { key: "comments", label: "Bình luận" },
] as const;

export default function ProfileForm({
  value,
  onChange,
  meta,
  voices,
  sections = ["channel", "language", "voice", "youtube", "comments"],
}: {
  value: Required<
    Pick<
      ProfileIn,
      | "name"
      | "topic"
      | "description"
      | "language"
      | "extra_languages"
      | "address_self"
      | "address_viewer"
      | "style"
      | "avoid"
    >
  > &
    ProfileIn;
  onChange: (patch: ProfileIn) => void;
  meta: ProfilesMeta;
  voices: Voice[];
  sections?: ("channel" | "language" | "voice" | "youtube" | "comments")[];
}) {
  const v = value;
  const yd = v.youtube_defaults ?? { privacy: "private", category_id: "22", tags: [], made_for_kids: null };
  const setYd = (patch: Partial<typeof yd>) => onChange({ youtube_defaults: { ...yd, ...patch } });
  const has = (s: (typeof sections)[number]) => sections.includes(s);
  const categories = [
    ...new Map(Object.values(meta.topics).map((t) => [String(t.category_id), String(t.label)])).entries(),
  ];

  return (
    <div className="pf-form">
      {has("channel") && (
        <fieldset id="pf-channel">
          <legend>Kênh</legend>
          <label className="yt-field">
            <span>Tên hồ sơ</span>
            <input value={v.name ?? ""} maxLength={100} onChange={(e) => onChange({ name: e.target.value })} />
          </label>
          <label className="yt-field">
            <span>Chủ đề</span>
            <select
              value={v.topic ?? "other"}
              onChange={(e) => {
                const t = e.target.value;
                onChange({
                  topic: t,
                  youtube_defaults: { ...yd, category_id: String(meta.topics[t]?.category_id ?? "22") },
                });
              }}
            >
              {Object.entries(meta.topics).map(([k, t]) => (
                <option key={k} value={k}>
                  {String(t.label)}
                </option>
              ))}
            </select>
          </label>
          <label className="yt-field">
            <span>Mô tả ngắn (trợ lý đọc để hiểu kênh)</span>
            <textarea
              rows={2}
              maxLength={1000}
              value={v.description ?? ""}
              onChange={(e) => onChange({ description: e.target.value })}
              placeholder="Ví dụ: nấu món Nhật tại nhà, giới thiệu nguyên liệu Nhật"
            />
          </label>
        </fieldset>
      )}

      {has("language") && (
        <fieldset id="pf-language">
          <legend>Ngôn ngữ</legend>
          <label className="yt-field">
            <span>Ngôn ngữ chính (chép lời, phụ đề, giọng đọc, YouTube)</span>
            <select value={v.language ?? "vi"} onChange={(e) => onChange({ language: e.target.value })}>
              {Object.entries(meta.languages).map(([k, l]) => (
                <option key={k} value={k}>
                  {l}
                </option>
              ))}
            </select>
          </label>
          <div className="yt-field">
            <span>Ngôn ngữ hay gặp thêm (cho trợ lý biết)</span>
            <span className="row">
              {Object.entries(meta.languages)
                .filter(([k]) => k !== v.language)
                .map(([k, l]) => (
                  <label key={k} className="row">
                    <input
                      type="checkbox"
                      checked={(v.extra_languages ?? []).includes(k)}
                      onChange={(e) =>
                        onChange({
                          extra_languages: e.target.checked
                            ? [...(v.extra_languages ?? []), k]
                            : (v.extra_languages ?? []).filter((x) => x !== k),
                        })
                      }
                    />
                    {l}
                  </label>
                ))}
            </span>
          </div>
        </fieldset>
      )}

      {has("voice") && (
        <fieldset id="pf-voice">
          <legend>Giọng văn</legend>
          <div className="yt-grid">
            <label className="yt-field">
              <span>Người nói xưng là</span>
              <input
                value={v.address_self ?? ""}
                maxLength={30}
                onChange={(e) => onChange({ address_self: e.target.value })}
              />
            </label>
            <label className="yt-field">
              <span>Gọi người xem là</span>
              <input
                value={v.address_viewer ?? ""}
                maxLength={30}
                onChange={(e) => onChange({ address_viewer: e.target.value })}
              />
            </label>
          </div>
          <label className="yt-field">
            <span>Phong cách</span>
            <input
              value={v.style ?? ""}
              maxLength={500}
              onChange={(e) => onChange({ style: e.target.value })}
              placeholder="thân mật, câu ngắn, có mẹo"
            />
          </label>
          <label className="yt-field">
            <span>Điều cần tránh</span>
            <input
              value={v.avoid ?? ""}
              maxLength={500}
              onChange={(e) => onChange({ avoid: e.target.value })}
              placeholder="ví dụ: không quảng cáo quá đà"
            />
          </label>
          <p className="muted pf-sample">
            Ví dụ: “
            {sampleSentence({
              address_self: v.address_self ?? "",
              address_viewer: v.address_viewer ?? "",
              topic: v.topic ?? "other",
            })}
            ”
          </p>
          <label className="yt-field">
            <span>Giọng đọc mặc định (Đọc phụ đề)</span>
            <select
              value={v.default_voice_id ?? ""}
              onChange={(e) => onChange({ default_voice_id: e.target.value || null })}
            >
              <option value="">Giọng tự động của model</option>
              {voices.map((x) => (
                <option key={x.id} value={x.id}>
                  {x.name}
                </option>
              ))}
            </select>
          </label>
        </fieldset>
      )}

      {has("youtube") && (
        <fieldset id="pf-youtube">
          <legend>Mặc định khi đăng YouTube</legend>
          <div className="yt-grid">
            <label className="yt-field">
              <span>Chế độ</span>
              <select value={yd.privacy} onChange={(e) => setYd({ privacy: e.target.value as typeof yd.privacy })}>
                <option value="private">Riêng tư</option>
                <option value="unlisted">Không công khai</option>
                <option value="public">Công khai</option>
              </select>
            </label>
            <label className="yt-field">
              <span>Danh mục</span>
              <select value={yd.category_id} onChange={(e) => setYd({ category_id: e.target.value })}>
                {categories.map(([id, label]) => (
                  <option key={id} value={id}>
                    {label} ({id})
                  </option>
                ))}
              </select>
            </label>
          </div>
          <label className="yt-field">
            <span>Thẻ hay dùng (cách nhau bằng dấu phẩy)</span>
            <input
              value={(yd.tags ?? []).join(", ")}
              onChange={(e) =>
                setYd({
                  tags: e.target.value
                    .split(",")
                    .map((t) => t.trim())
                    .filter(Boolean),
                })
              }
            />
          </label>
          <span className="row">
            Dành cho trẻ em:
            <label className="row">
              <input
                type="radio"
                checked={yd.made_for_kids === false}
                onChange={() => setYd({ made_for_kids: false })}
              />{" "}
              Không
            </label>
            <label className="row">
              <input type="radio" checked={yd.made_for_kids === true} onChange={() => setYd({ made_for_kids: true })} />{" "}
              Có
            </label>
            <label className="row">
              <input type="radio" checked={yd.made_for_kids == null} onChange={() => setYd({ made_for_kids: null })} />{" "}
              Hỏi mỗi lần
            </label>
          </span>
        </fieldset>
      )}

      {has("comments") && (
        <fieldset id="pf-comments" className="pf-wide">
          <legend>Quy tắc trả lời bình luận (trợ lý theo đúng văn bản này)</legend>
          <textarea
            rows={10}
            value={v.comment_rules ?? ""}
            onChange={(e) => onChange({ comment_rules: e.target.value })}
            className="pf-rules"
            aria-label="Quy tắc trả lời bình luận"
          />
          <button
            type="button"
            onClick={() => onChange({ comment_rules: "" })}
            title="Xoá trắng rồi lưu: dùng lại bộ quy tắc mặc định"
          >
            Về bộ quy tắc mặc định
          </button>
        </fieldset>
      )}
    </div>
  );
}
