"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { api, errorMessage, type Project, type Schemas } from "@/lib/api";

import AgentChat from "./AgentChat";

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

/** "Trợ lý": how to open the assistant (Claude Code, decision 0011) and everything it did. */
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
    <div className="list">
      <section className="card" aria-labelledby="agent-chat">
        <div className="row">
          <h2 id="agent-chat" style={{ marginRight: "auto" }}>
            Trò chuyện với trợ lý
          </h2>
          <select value={projectId} onChange={(e) => setProjectId(e.target.value)} aria-label="Project đang làm">
            <option value="">Chưa chọn project</option>
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </div>
        <p className="muted">
          Trợ lý là Claude Code của bạn (dùng hạn mức gói Claude), chỉ dùng được các thao tác của app: không chạy lệnh,
          không đọc file. Chọn project để trợ lý biết đang làm việc với video nào; trong editor bấm nút Trợ lý trên đầu
          trang.
        </p>
        <AgentChat key={projectId || "all"} projectId={projectId || undefined} />
      </section>

      <details className="card agent-how">
        <summary>Hoặc mở trợ lý trong cửa sổ terminal riêng</summary>
        <div className="row" style={{ marginTop: "var(--sp-2)" }}>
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

      <section className="card" aria-labelledby="agent-log">
        <div className="row">
          <h2 id="agent-log" style={{ marginRight: "auto" }}>
            Trợ lý đã làm gì
          </h2>
          <label className="row">
            <input type="checkbox" checked={showReads} onChange={(e) => setShowReads(e.target.checked)} />
            cả lượt chỉ đọc
          </label>
        </div>
        {error && <p className="error">{error}</p>}
        {actions && !shown.length && <p className="muted">Chưa có việc gì.</p>}
        {shown.length > 0 && (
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
        )}
      </section>
    </div>
  );
}
