"use client";

import { useCallback, useEffect, useState } from "react";

import { api, errorMessage, type Schemas } from "@/lib/api";
import type { Profile, ProfileIn, ProfilesMeta } from "@/lib/profiles";

import ProfileForm, { PROFILE_SECTIONS } from "./ProfileForm";

/** "Hồ sơ" page (P3): the channel profiles, each with its language, voice, publishing defaults
 * and comment rules. Projects pick one; the assistant follows it. */
export default function ProfilesPanel() {
  const [list, setList] = useState<Profile[]>([]);
  const [meta, setMeta] = useState<ProfilesMeta | null>(null);
  const [voices, setVoices] = useState<Schemas["VoiceOut"][]>([]);
  const [sel, setSel] = useState<string | null>(null);
  const [draft, setDraft] = useState<ProfileIn | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [confirmDel, setConfirmDel] = useState(false);

  const load = useCallback(async () => {
    const [l, m, v] = await Promise.all([
      api.GET("/api/profiles"),
      api.GET("/api/profiles/meta"),
      api.GET("/api/voices"),
    ]);
    if (l.data) setList(l.data);
    if (m.data) setMeta(m.data);
    if (v.data) setVoices(v.data);
    return l.data ?? [];
  }, []);
  useEffect(() => {
    // loads from the API after mount (setState happens when the answer arrives)
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load().then((l) => l[0] && setSel((s) => s ?? l.find((p) => p.is_default)?.id ?? l[0].id));
  }, [load]);

  const current = list.find((p) => p.id === sel) ?? null;
  const value = current ? { ...current, ...draft } : null;
  const dirty = !!draft && Object.keys(draft).length > 0;

  async function save() {
    if (!current || !draft) return;
    const { data, error } = await api.PATCH("/api/profiles/{profile_id}", {
      params: { path: { profile_id: current.id } },
      body: draft,
    });
    if (!data) return setNote(errorMessage(error));
    setDraft(null);
    setNote("Đã lưu hồ sơ.");
    void load();
  }

  async function create() {
    const { data, error } = await api.POST("/api/profiles", { body: { name: "Kênh mới", topic: "other" } });
    if (!data) return setNote(errorMessage(error));
    await load();
    setSel(data.id);
    setDraft(null);
  }

  async function makeDefault() {
    if (!current) return;
    await api.POST("/api/profiles/{profile_id}/default", { params: { path: { profile_id: current.id } } });
    void load();
  }

  async function remove() {
    if (!current) return;
    const { error, response } = await api.DELETE("/api/profiles/{profile_id}", {
      params: { path: { profile_id: current.id } },
    });
    setConfirmDel(false);
    if (!response.ok) return setNote(errorMessage(error));
    setSel(null);
    const l = await load();
    setSel(l[0]?.id ?? null);
  }

  return (
    <>
      <header className="page-head">
        <h1>Hồ sơ kênh</h1>
        <span className="muted">
          Ngôn ngữ, giọng văn, mặc định khi đăng và quy tắc bình luận của từng kênh. Project mới dùng hồ sơ mặc định.
        </span>
      </header>
      <div className="pf-page">
        <aside className="card pf-list" aria-label="Danh sách hồ sơ">
          {list.map((p) => (
            <button
              key={p.id}
              className={`pf-item ${p.id === sel ? "active" : ""}`}
              aria-current={p.id === sel ? "true" : undefined}
              onClick={() => {
                setSel(p.id);
                setDraft(null);
                setConfirmDel(false);
              }}
            >
              <strong>{p.name}</strong>
              <span className="muted">
                {String(meta?.topics[p.topic]?.label ?? p.topic)} · {p.projects} project
                {p.is_default ? " · mặc định" : ""}
              </span>
            </button>
          ))}
          <button onClick={() => void create()}>+ Hồ sơ mới</button>
        </aside>

        <section className="card pf-edit" aria-label="Sửa hồ sơ">
          {!value || !meta ? (
            <p className="muted">…</p>
          ) : (
            <>
              <div className="row">
                <h2 style={{ marginRight: "auto" }}>{value.name}</h2>
                {!current?.is_default && <button onClick={() => void makeDefault()}>Đặt làm mặc định</button>}
                {!current?.is_default &&
                  (confirmDel ? (
                    <>
                      <span className="muted">Xoá hồ sơ này?</span>
                      <button className="danger" onClick={() => void remove()}>
                        Xoá
                      </button>
                      <button onClick={() => setConfirmDel(false)}>Thôi</button>
                    </>
                  ) : (
                    <button className="danger" onClick={() => setConfirmDel(true)}>
                      Xoá…
                    </button>
                  ))}
              </div>
              <nav className="pf-toc" aria-label="Các phần của hồ sơ">
                {PROFILE_SECTIONS.map((x) => (
                  <button
                    key={x.key}
                    type="button"
                    className="linklike"
                    onClick={() => document.getElementById(`pf-${x.key}`)?.scrollIntoView({ block: "start" })}
                  >
                    {x.label}
                  </button>
                ))}
              </nav>
              <p className="muted">
                {current?.youtube_channel_id
                  ? "Đã gắn kênh YouTube (xem tab YouTube)."
                  : "Chưa gắn kênh YouTube (tab YouTube)."}{" "}
                Project mới dùng hồ sơ mặc định; đổi hồ sơ của project ở trang Project.
              </p>
              <ProfileForm
                value={
                  { ...value, extra_languages: value.extra_languages ?? [] } as Parameters<
                    typeof ProfileForm
                  >[0]["value"]
                }
                onChange={(patch) => setDraft((d) => ({ ...(d ?? {}), ...patch }))}
                meta={meta}
                voices={voices}
              />
              <div className="row pf-actions">
                {note && <span className="muted">{note}</span>}
                <span style={{ flex: 1 }} />
                <button disabled={!dirty} onClick={() => setDraft(null)}>
                  Bỏ thay đổi
                </button>
                <button className="primary" disabled={!dirty} onClick={() => void save()}>
                  Lưu hồ sơ
                </button>
              </div>
            </>
          )}
        </section>
      </div>
    </>
  );
}
