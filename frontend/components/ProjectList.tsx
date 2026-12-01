"use client";

import { Ellipsis, Film, Search } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";

import ContextMenu, { type ContextItem } from "@/components/ui/ContextMenu";
import { api, errorMessage, timelineFrameUrl } from "@/lib/api";
import type { Profile } from "@/lib/profiles";
import {
  FILTERS,
  formatLength,
  KIND_LABEL,
  kindCounts,
  SORTS,
  uploadState,
  visibleCards,
  type CardSort,
  type KindFilter,
  type ProjectCard,
} from "@/lib/projects";

/** The Project page (U5a, docs/outer-pages-ui-proposal.md §3.2): a grid of cards. */
export default function ProjectList() {
  const router = useRouter();
  const [cards, setCards] = useState<ProjectCard[] | null>(null);
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [profileId, setProfileId] = useState("");
  const [kind, setKind] = useState<KindFilter>("all");
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<CardSort>("updated");
  const [menu, setMenu] = useState<{ x: number; y: number; card: ProjectCard } | null>(null);

  const load = useCallback(
    () =>
      api.GET("/api/projects/cards").then(
        ({ data, error }) => (data ? setCards(data) : setError(`Không kết nối được API: ${errorMessage(error)}`)),
        (e: unknown) => setError(`Không kết nối được API (${String(e)}). Backend đã chạy chưa?`),
      ),
    [],
  );

  useEffect(() => {
    // first run: the setup wizard (P4)
    void api.GET("/api/profiles/meta").then(({ data }) => data?.setup_needed && router.replace("/setup"));
    void api.GET("/api/profiles").then(({ data }) => {
      if (!data) return;
      setProfiles(data);
      setProfileId((v) => v || (data.find((p) => p.is_default)?.id ?? ""));
    });
    api.GET("/api/projects/cards").then(
      ({ data, error }) => (data ? setCards(data) : setError(`Không kết nối được API: ${errorMessage(error)}`)),
      (e: unknown) => setError(`Không kết nối được API (${String(e)}). Backend đã chạy chưa?`),
    );
  }, [router]);

  const shown = useMemo(() => (cards ? visibleCards(cards, kind, query, sort) : []), [cards, kind, query, sort]);
  const counts = useMemo(() => kindCounts(cards ?? []), [cards]);

  async function create(e: React.FormEvent) {
    e.preventDefault();
    const { data, error } = await api.POST("/api/projects", {
      body: { name: name.trim(), profile_id: profileId || null },
    });
    if (data) router.push(`/projects/${data.id}`);
    else setError(errorMessage(error));
  }

  async function remove(c: ProjectCard) {
    if (!window.confirm(`Xoá project "${c.name}"? (File media trong data/ vẫn được giữ)`)) return;
    await api.DELETE("/api/projects/{project_id}", { params: { path: { project_id: c.id } } });
    await load();
  }

  async function moveTo(c: ProjectCard, profile: string) {
    await api.PATCH("/api/projects/{project_id}", {
      params: { path: { project_id: c.id } },
      body: { profile_id: profile },
    });
    await load();
  }

  function items(c: ProjectCard): ContextItem[] {
    const out: ContextItem[] = [{ label: "Mở", onSelect: () => router.push(`/projects/${c.id}`) }];
    if (c.video_id) {
      out.push({
        label: "Xem trên YouTube",
        onSelect: () => window.open(`https://www.youtube.com/watch?v=${c.video_id}`, "_blank", "noopener"),
      });
    }
    for (const p of profiles) {
      if (profiles.length > 1 && p.id !== c.profile_id) {
        out.push({ label: `Chuyển sang hồ sơ "${p.name}"`, onSelect: () => void moveTo(c, p.id) });
      }
    }
    out.push("separator", { label: "Xoá project…", danger: true, onSelect: () => void remove(c) });
    return out;
  }

  const profileName = (id: string | null | undefined) => profiles.find((p) => p.id === id)?.name;

  return (
    <div className="pl">
      <header className="page-head">
        <h1>Project</h1>
        <form className="pl-new" onSubmit={create}>
          <input
            placeholder="Tên project mới"
            aria-label="Tên project mới"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
          {profiles.length > 1 && (
            <select
              value={profileId}
              onChange={(e) => setProfileId(e.target.value)}
              aria-label="Hồ sơ kênh của project mới"
            >
              {profiles.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          )}
          <button className="primary" disabled={!name.trim()}>
            Tạo project
          </button>
        </form>
      </header>

      <div className="pl-tools">
        <div className="segmented" role="group" aria-label="Loại project">
          {FILTERS.map((f) => (
            <button key={f.value} type="button" aria-pressed={kind === f.value} onClick={() => setKind(f.value)}>
              {f.label} <span className="pl-count">{counts[f.value]}</span>
            </button>
          ))}
        </div>
        <label className="pl-search">
          <Search size={14} aria-hidden />
          <input
            type="search"
            placeholder="Tìm theo tên (không cần dấu)"
            aria-label="Tìm project theo tên"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </label>
        <label className="pl-sort">
          <span className="muted">Sắp xếp</span>
          <select value={sort} onChange={(e) => setSort(e.target.value as CardSort)}>
            {SORTS.map((s) => (
              <option key={s.value} value={s.value}>
                {s.label}
              </option>
            ))}
          </select>
        </label>
      </div>

      {error && <div className="error">{error}</div>}
      {cards === null && !error && <div className="muted">Đang tải…</div>}
      {cards?.length === 0 && <div className="muted">Chưa có project nào. Đặt tên rồi bấm Tạo project.</div>}
      {cards && cards.length > 0 && shown.length === 0 && (
        <div className="muted">Không có project nào khớp bộ lọc.</div>
      )}

      <ul className="pl-grid">
        {shown.map((c) => {
          const up = uploadState(c);
          const prof = profiles.length > 1 ? profileName(c.profile_id) : undefined;
          return (
            <li
              key={c.id}
              className="pl-card"
              onContextMenu={(e) => {
                e.preventDefault();
                setMenu({ x: e.clientX, y: e.clientY, card: c });
              }}
            >
              <Link href={`/projects/${c.id}`} className="pl-link">
                <div className="pl-cover">
                  <Film size={28} aria-hidden className="pl-noimg" />
                  {c.cover_ms != null && (
                    // eslint-disable-next-line @next/next/no-img-element -- a frame served by the local API
                    <img
                      src={timelineFrameUrl(c.id, c.cover_ms)}
                      alt=""
                      loading="lazy"
                      onError={(e) => (e.currentTarget.hidden = true)}
                    />
                  )}
                  <span className="pl-kind">
                    {KIND_LABEL[c.kind]}
                    {c.duration_ms > 0 && ` · ${formatLength(c.duration_ms)}`}
                  </span>
                </div>
                <div className="pl-body">
                  <strong className="pl-name" title={c.name}>
                    {c.name}
                  </strong>
                  <span className="pl-meta">
                    {up && <span className={`pl-state ${up.tone}`}>{up.label}</span>}
                    {c.views != null && <span className="muted">{c.views.toLocaleString("vi-VN")} lượt xem ·</span>}
                    <span className="muted">
                      sửa {new Date(c.updated_at).toLocaleString("vi-VN", { dateStyle: "short", timeStyle: "short" })}
                    </span>
                    {prof && <span className="muted">· {prof}</span>}
                  </span>
                </div>
              </Link>
              <button
                type="button"
                className="icon-btn pl-more"
                aria-label={`Thêm thao tác cho ${c.name}`}
                title="Thêm thao tác"
                onClick={(e) => {
                  const r = e.currentTarget.getBoundingClientRect();
                  setMenu({ x: r.left, y: r.bottom + 2, card: c });
                }}
              >
                <Ellipsis size={16} aria-hidden />
              </button>
            </li>
          );
        })}
      </ul>
      {menu && <ContextMenu x={menu.x} y={menu.y} items={items(menu.card)} onClose={() => setMenu(null)} />}
    </div>
  );
}
