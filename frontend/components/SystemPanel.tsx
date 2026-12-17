"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import AssistantApiSettings from "@/components/AssistantApiSettings";
import { API_URL, api, errorMessage, type Schemas } from "@/lib/api";
import { cleanable, formatBytes, type RendersUsage } from "@/lib/renders";

type System = Schemas["SystemOut"];
type LogName = "api" | "worker-cpu" | "worker-gpu" | "frontend";

const LOG_LABEL: Record<LogName, string> = {
  api: "API",
  "worker-cpu": "Worker CPU",
  "worker-gpu": "Worker GPU",
  frontend: "Giao diện",
};
const JOB_LABEL: Record<string, string> = {
  ingest_asset: "nhập file",
  analyze_asset: "phân tích",
  transcribe_asset: "chép lời",
  render: "render",
  narrate: "đọc phụ đề",
};

/** Is everything that should run actually running? (for the dot on the top-bar button) */
export function systemHealthy(s: System | null): boolean | null {
  if (!s) return null;
  return s.db_ok && s.workers.every((w) => w.alive);
}

function Row({ ok, name, children }: { ok: boolean | null; name: string; children: React.ReactNode }) {
  return (
    <div className={`sys-tile${ok === false ? " bad" : ""}`}>
      <div className="sys-tile-name">
        <span className={`dot ${ok === null ? "" : ok ? "dot-ok" : "dot-bad"}`} aria-hidden="true" />
        {name}
      </div>
      <div className="sys-tile-body">
        <span className="sr-only">{ok === null ? "" : ok ? "chạy: " : "lỗi: "}</span>
        {children}
      </div>
    </div>
  );
}

/** "Hệ thống": the services on this machine (API, workers, Postgres, GPU, TTS)
 * and their logs (page /system). The editor only shows a warning link here when something is down. */
export default function SystemPanel() {
  const [sys, setSys] = useState<System | null>(null);
  const [down, setDown] = useState<string | null>(null);
  const [log, setLog] = useState<LogName>("api");
  const [lines, setLines] = useState<string[] | null>(null);
  const [logError, setLogError] = useState<string | null>(null);
  const pre = useRef<HTMLPreElement>(null);
  const [loggingIn, setLoggingIn] = useState(false);
  const [loginNote, setLoginNote] = useState<string | null>(null);
  const [usage, setUsage] = useState<RendersUsage | null>(null);
  const [cleaning, setCleaning] = useState(false);
  const [cleanNote, setCleanNote] = useState<string | null>(null);

  // scans the disk: on open and after cleaning, not on the 3 s status poll
  const loadUsage = useCallback(
    () =>
      api.GET("/api/system/renders").then(
        ({ data }) => setUsage(data ?? null),
        () => setUsage(null),
      ),
    [],
  );
  useEffect(() => {
    void loadUsage();
  }, [loadUsage]);

  // deleting files is not undoable: confirm, and say what stays
  const cleanRenders = async () => {
    if (!usage) return;
    const c = cleanable(usage);
    if (
      !window.confirm(
        `Xoá ${c.files} file (${formatBytes(c.bytes)}): bản render đã đăng lên YouTube và file render dở? ` +
          "Bản render chưa đăng hoặc đang chờ đăng được giữ lại.",
      )
    )
      return;
    setCleaning(true);
    const { data, error } = await api.POST("/api/system/renders/cleanup");
    setCleaning(false);
    if (data) {
      setUsage(data.after);
      setCleanNote(`Đã xoá ${data.deleted_files} file, lấy lại ${formatBytes(data.freed_bytes)}.`);
    } else setCleanNote(errorMessage(error));
  };

  // the app only opens Claude Code's own login window; it never sees the login itself
  const login = async () => {
    setLoggingIn(true);
    try {
      const r = await fetch(`${API_URL}/api/agent/login`, { method: "POST", headers: { "X-EasyVideo": "login" } });
      setLoginNote(
        r.ok
          ? "Đã mở cửa sổ đăng nhập: làm theo trên trình duyệt, xong thì trang này tự cập nhật."
          : `Không mở được: ${r.status}`,
      );
    } finally {
      setLoggingIn(false);
    }
  };

  const load = useCallback(
    () =>
      api.GET("/api/system").then(
        ({ data, error }) => {
          setSys(data ?? null);
          setDown(data ? null : errorMessage(error));
        },
        (e: unknown) => {
          setSys(null);
          setDown(`Không kết nối được API: ${String(e)}`);
        },
      ),
    [],
  );
  const loadLog = useCallback(
    (name: LogName) =>
      api
        .GET("/api/system/logs/{name}", { params: { path: { name }, query: { lines: 300 } } })
        .then(({ data, error }) => {
          setLines(data?.lines ?? null);
          setLogError(data ? null : errorMessage(error));
        }),
    [],
  );

  useEffect(() => {
    void load();
    const t = window.setInterval(() => void load(), 3000);
    return () => window.clearInterval(t);
  }, [load]);
  useEffect(() => {
    void loadLog(log);
  }, [log, loadLog]);
  useEffect(() => {
    if (pre.current) pre.current.scrollTop = pre.current.scrollHeight;
  }, [lines]);

  const workers = new Map((sys?.workers ?? []).map((w) => [w.queue, w]));
  const worker = (q: "cpu" | "gpu", name: string) => {
    const w = workers.get(q);
    const job = w?.job as { kind?: string } | null | undefined;
    const waiting = sys?.queued[q] ?? 0;
    return (
      <Row ok={sys ? !!w?.alive : null} name={name}>
        {!w?.alive
          ? "không chạy — chạy lại scripts\\start.ps1"
          : job?.kind
            ? `đang ${JOB_LABEL[job.kind] ?? job.kind}`
            : "rảnh"}
        {waiting > 0 && ` · ${waiting} việc đang chờ`}
      </Row>
    );
  };

  return (
    <div className="sys-page">
      <header className="page-head">
        <h1 id="system-title">Hệ thống</h1>
      </header>
      {down ? (
        <p className="error">{down}. Chạy lại scripts\start.ps1.</p>
      ) : (
        <div className="sys-grid" aria-labelledby="system-title">
          <Row ok={sys ? true : null} name="API">
            {sys ? `chạy (PID ${sys.api_pid})` : "…"}
          </Row>
          <Row ok={sys ? sys.db_ok : null} name="Postgres">
            {sys ? (sys.db_ok ? "kết nối được" : "không kết nối được — bật Docker Desktop") : "…"}
          </Row>
          {worker("cpu", "Worker CPU")}
          {worker("gpu", "Worker GPU")}
          <Row ok={sys ? !!sys.gpu : null} name="GPU">
            {sys?.gpu
              ? `${sys.gpu.name} · ${(sys.gpu.memory_used_mb / 1024).toFixed(1)}/${(sys.gpu.memory_total_mb / 1024).toFixed(1)} GB · ${sys.gpu.utilization}%`
              : "không thấy GPU NVIDIA (render và chép lời chạy bằng CPU, chậm hơn)"}
          </Row>
          <Row ok={sys ? sys.claude.installed && sys.claude.logged_in : null} name="Claude Code">
            {!sys ? (
              "…"
            ) : !sys.claude.installed ? (
              (sys.claude.error ?? "chưa cài") + " — trợ lý không chạy được"
            ) : sys.claude.logged_in ? (
              `đã đăng nhập${sys.claude.plan ? ` (gói ${sys.claude.plan})` : ""}${
                sys.claude.expires_at
                  ? `, phiên tới ${new Date(sys.claude.expires_at).toLocaleDateString("vi-VN")}`
                  : ""
              }`
            ) : (
              <span className="row">
                chưa đăng nhập
                <button disabled={loggingIn} onClick={() => void login()}>
                  Đăng nhập Claude Code
                </button>
              </span>
            )}
          </Row>
          <Row ok={sys ? sys.tts_installed : null} name="Giọng đọc">
            {sys?.tts_installed ? "đã cài" : "chưa cài (cd tts; uv sync)"}
          </Row>
          <Row ok={sys ? sys.disk_free_gb > 10 : null} name="Ổ đĩa">
            {sys ? `còn trống ${sys.disk_free_gb} GB` : "…"}
          </Row>
          <Row ok={null} name="Bản render">
            {!usage ? (
              "…"
            ) : (
              <span className="row">
                {usage.total.files} file · {formatBytes(usage.total.bytes)}
                {cleanable(usage).files > 0 &&
                  ` · dọn được ${formatBytes(cleanable(usage).bytes)} (đã đăng lên YouTube hoặc render dở)`}
                {cleanable(usage).files > 0 && (
                  <button className="danger" disabled={cleaning} onClick={() => void cleanRenders()}>
                    {cleaning ? "Đang dọn…" : "Dọn bản render"}
                  </button>
                )}
              </span>
            )}
          </Row>
        </div>
      )}
      {loginNote && <p className="muted">{loginNote}</p>}
      {cleanNote && (
        <p className="muted" role="status">
          {cleanNote}
        </p>
      )}
      <AssistantApiSettings />
      <section className="card sys-log-card" aria-label="Log">
        <div className="row">
          <h2>Log</h2>
          <label className="row">
            <span className="sr-only">Dịch vụ</span>
            <select value={log} onChange={(e) => setLog(e.target.value as LogName)} aria-label="Log của dịch vụ">
              {(Object.keys(LOG_LABEL) as LogName[]).map((n) => (
                <option key={n} value={n}>
                  {LOG_LABEL[n]}
                </option>
              ))}
            </select>
          </label>
          <button onClick={() => void loadLog(log)}>Tải lại</button>
        </div>
        {logError ? (
          <p className="muted">{logError}</p>
        ) : (
          <pre ref={pre} className="system-log mono">
            {(lines ?? []).join("\n") || "…"}
          </pre>
        )}
      </section>
    </div>
  );
}
