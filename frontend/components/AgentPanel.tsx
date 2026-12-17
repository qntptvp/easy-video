"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import AgentChat from "@/components/AgentChat";
import { api, errorMessage, type Project, type Schemas } from "@/lib/api";

type Action = Schemas["AgentActionOut"];

const COMMAND = "powershell -ExecutionPolicy Bypass -File scripts\\agent.ps1";

// tools that only read: hidden unless asked for, so the log shows what the assistant DID
const READ_TOOLS = new Set([
  "list_projects",
  "get_timeline",
  "get_transcript",
  "get_captions",
  "get_scenes",
  "get_frames",
  "operation_help",
  "get_glossary",
  "list_voices",
  "get_narration",
]);

const time = (iso: string) =>
  new Date(iso).toLocaleString("vi-VN", { hour: "2-digit", minute: "2-digit", day: "2-digit", month: "2-digit" });

/** "Trợ lý": a chat about the whole channel (Claude Code or the API, decision 0020), the
 * terminal command, and everything the assistant did. */
export default function AgentPanel() {
  const [actions, setActions] = useState<Action[] | null>(null);
  const [projects, setProjects] = useState<Project[]>([]);
  const [projectId, setProjectId] = useState("");
  const [showReads, setShowReads] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  const load = useCallback(
    () =>
      api
        .GET("/api/agent-actions", { params: { query: { limit: 300, project_id: projectId || undefined } } })
        .then(({ data, error: e }) => {
          setActions(data ?? null);
          setError(data ? null : errorMessage(e));
        }),
    [projectId],
  );
  useEffect(() => {
    void load();
    const t = window.setInterval(() => void load(), 5000);
    return () => window.clearInterval(t);
  }, [load]);
  useEffect(() => {
    void api.GET("/api/projects").then(({ data }) => data && setProjects(data));
  }, []);

  const names = new Map(projects.map((p) => [p.id, p.name]));
  const shown = (actions ?? []).filter((a) => showReads || !READ_TOOLS.has(a.tool) || !a.ok);

  return (
    <div className="agent-page">
      <header className="page-head">
        <h1 id="agent-how">Trợ lý</h1>
        <span className="muted agent-intro">
          Hỏi về cả kênh ở đây, bằng Claude Code (hạn mức gói Claude, tra web được) hoặc model qua API (cài ở trang Hệ
          thống). Trợ lý chỉ dùng các thao tác của app. Sửa một video: mở project rồi bấm <strong>Trợ lý</strong> trên
          đầu trang editor.
        </span>
        <details className="agent-term">
          <summary>Mở trong terminal…</summary>
          <div className="row agent-term-pop">
            <code className="agent-cmd">{COMMAND}</code>
            <button
              onClick={() =>
                void navigator.clipboard.writeText(COMMAND).then(() => {
                  setCopied(true);
                  window.setTimeout(() => setCopied(false), 1500);
                })
              }
            >
              {copied ? "Đã chép" : "Chép lệnh"}
            </button>
          </div>
        </details>
      </header>

      <div className="agent-body">
        <section className="card agent-chat" aria-label="Trò chuyện với trợ lý">
          <AgentChat />
        </section>
        <section className="card agent-log" aria-labelledby="agent-log">
          <div className="row">
            <h2 id="agent-log" style={{ marginRight: "auto" }}>
              Trợ lý đã làm gì
            </h2>
            <select value={projectId} onChange={(e) => setProjectId(e.target.value)} aria-label="Lọc theo project">
              <option value="">Mọi project</option>
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
            <label className="row">
              <input type="checkbox" checked={showReads} onChange={(e) => setShowReads(e.target.checked)} />
              cả lượt chỉ đọc
            </label>
          </div>
          {error && <p className="error">{error}</p>}
          {actions && !shown.length && <p className="muted">Chưa có việc gì.</p>}
          {shown.length > 0 && (
            <div className="agent-scroll">
              <table className="agent-table">
                <thead>
                  <tr>
                    <th>Lúc</th>
                    <th>Project</th>
                    <th>Việc</th>
                    <th>Phiên bản</th>
                  </tr>
                </thead>
                <tbody>
                  {shown.map((a) => (
                    <tr key={a.id} className={a.ok ? "" : "agent-failed"}>
                      <td className="mono">{time(a.created_at)}</td>
                      <td>
                        {a.project_id ? (
                          <Link href={`/projects/${a.project_id}`}>{names.get(a.project_id) ?? "project đã xoá"}</Link>
                        ) : (
                          <span className="muted">—</span>
                        )}
                      </td>
                      <td>
                        {a.summary ?? <span className="mono">{a.tool}</span>}
                        {a.summary && <span className="muted mono"> · {a.tool}</span>}
                        {!a.ok && <div className="error">Lỗi: {a.error}</div>}
                      </td>
                      <td className="mono">
                        {a.version_after != null ? `${a.version_before ?? "?"} → ${a.version_after}` : ""}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
