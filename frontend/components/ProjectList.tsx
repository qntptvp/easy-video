"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { api, errorMessage, type Project } from "@/lib/api";
import type { Profile } from "@/lib/profiles";

export default function ProjectList() {
  const router = useRouter();
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [profileId, setProfileId] = useState("");

  const load = useCallback(
    () =>
      api.GET("/api/projects").then(
        ({ data, error }) => (data ? setProjects(data) : setError(`Không kết nối được API: ${errorMessage(error)}`)),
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
    api.GET("/api/projects").then(
      ({ data, error }) => (data ? setProjects(data) : setError(`Không kết nối được API: ${errorMessage(error)}`)),
      (e: unknown) => setError(`Không kết nối được API (${String(e)}). Backend đã chạy chưa?`),
    );
  }, [router]);

  async function create(e: React.FormEvent) {
    e.preventDefault();
    const { data, error } = await api.POST("/api/projects", {
      body: { name: name.trim(), profile_id: profileId || null },
    });
    if (data) router.push(`/projects/${data.id}`);
    else setError(errorMessage(error));
  }

  async function remove(p: Project) {
    if (!window.confirm(`Xoá project "${p.name}"? (File media trong data/ vẫn được giữ)`)) return;
    await api.DELETE("/api/projects/{project_id}", { params: { path: { project_id: p.id } } });
    await load();
  }

  return (
    <div className="list">
      <form className="card row" onSubmit={create}>
        <input
          placeholder="Tên project mới"
          value={name}
          onChange={(e) => setName(e.target.value)}
          style={{ flex: 1 }}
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
      {error && <div className="error">{error}</div>}
      {projects === null && !error && <div className="muted">Đang tải…</div>}
      {projects?.length === 0 && <div className="muted">Chưa có project nào.</div>}
      {projects?.map((p) => (
        <div key={p.id} className="card row" style={{ justifyContent: "space-between" }}>
          <div>
            <Link href={`/projects/${p.id}`}>
              <strong>{p.name}</strong>
            </Link>
            <div className="muted">
              phiên bản {p.head_version} · sửa lần cuối {new Date(p.updated_at).toLocaleString("vi-VN")}
            </div>
          </div>
          <span className="row">
            {profiles.length > 1 && (
              <select
                value={p.profile_id ?? ""}
                aria-label={`Hồ sơ kênh của ${p.name}`}
                title="Hồ sơ kênh: ngôn ngữ, giọng văn, mặc định khi đăng, kênh YouTube"
                onChange={(e) =>
                  void api
                    .PATCH("/api/projects/{project_id}", {
                      params: { path: { project_id: p.id } },
                      body: { profile_id: e.target.value },
                    })
                    .then(() => load())
                }
              >
                {profiles.map((x) => (
                  <option key={x.id} value={x.id}>
                    {x.name}
                  </option>
                ))}
              </select>
            )}
            <button className="danger" onClick={() => remove(p)}>
              Xoá
            </button>
          </span>
        </div>
      ))}
    </div>
  );
}
