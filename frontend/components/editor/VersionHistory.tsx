"use client";

import { useEffect, useState } from "react";

import { api, errorMessage, type Schemas } from "@/lib/api";
import { formatMs } from "@/lib/timeline-math";

type Version = Schemas["VersionOut"];

const ACTOR: Record<Version["actor"], string> = { user: "bạn", agent: "trợ lý", system: "hệ thống" };

/** One-line Vietnamese summary of a stored operation. */
export function describeOp(op: Record<string, unknown>): string {
  const ms = (k: string) => (typeof op[k] === "number" ? formatMs(op[k] as number) : "?");
  switch (op.op) {
    case "insert_clip":
      return `Chèn clip${op.at_ms != null ? ` tại ${ms("at_ms")}` : " vào cuối"}`;
    case "cut_range":
      return `Cắt ${ms("start_ms")} → ${ms("end_ms")}`;
    case "split_clip":
      return `Tách tại ${ms("at_ms")}`;
    case "delete_clip":
      return "Xoá clip";
    case "move_clip":
      return `Chuyển clip tới vị trí ${Number(op.to_index) + 1}`;
    case "trim_clip":
      return `Trim clip (nguồn ${op.in_ms != null ? ms("in_ms") : "…"} → ${op.out_ms != null ? ms("out_ms") : "…"})`;
    case "set_output":
      return "Đổi thiết lập đầu ra";
    default:
      return String(op.op);
  }
}

type Props = {
  projectId: string;
  headVersion: number;
  onRender: (version: number) => void;
};

export default function VersionHistory({ projectId, headVersion, onRender }: Props) {
  const [versions, setVersions] = useState<Version[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    if (!open) return;
    api
      .GET("/api/projects/{project_id}/timeline/versions", { params: { path: { project_id: projectId } } })
      .then(({ data, error }) => (data ? setVersions(data) : setError(errorMessage(error))));
  }, [open, projectId, headVersion]);

  return (
    <div style={{ marginTop: 20 }}>
      <h2 style={{ cursor: "pointer" }} onClick={() => setOpen((o) => !o)}>
        {open ? "▾" : "▸"} Lịch sử phiên bản
      </h2>
      {open && error && <div className="error">{error}</div>}
      {open && (
        <div className="list">
          {versions.map((v) => (
            <div
              key={v.version}
              className="asset"
              style={v.version === headVersion ? { borderColor: "var(--accent)" } : undefined}
            >
              <div className="row" style={{ justifyContent: "space-between" }}>
                <strong>
                  v{v.version}
                  {v.version === headVersion && " · hiện tại"}
                </strong>
                <span className="muted">
                  {ACTOR[v.actor]} · {new Date(v.created_at).toLocaleTimeString("vi-VN")}
                </span>
              </div>
              <div className="muted" style={{ fontSize: 12 }}>
                {v.ops.length === 0 ? "Tạo project" : v.ops.map((op) => describeOp(op)).join(" · ")}
              </div>
              {v.ops.length > 0 && (
                <button style={{ marginTop: 4 }} onClick={() => onRender(v.version)}>
                  Render bản này
                </button>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
