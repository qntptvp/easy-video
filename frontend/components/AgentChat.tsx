"use client";

import { useEffect, useRef, useState } from "react";

import {
  applyEvent,
  followChat,
  MAX_ITEMS,
  sendChat,
  stopChat,
  type ChatEvent,
  type ChatItem,
  type ChatState,
} from "@/lib/agent-chat";
import { api } from "@/lib/api";

const SUGGESTIONS = [
  "Bỏ các đoạn nói hỏng, nói lại",
  "Sửa chữ phụ đề theo ngữ cảnh",
  "Chọn 3 đoạn hay làm Shorts",
  "Viết tiêu đề, mô tả và chapter YouTube",
  "Video này không có tiếng: xem hình rồi viết lời thành phụ đề",
];
// with no project open (the Assistant page): the channel as a whole
const CHANNEL_SUGGESTIONS = [
  "Tuần này Short nào chạy tốt nhất, vì sao?",
  "Đề xuất Short tiếp theo từ video trong kho",
  "Bình luận mới có gì cần trả lời?",
  "Lên kế hoạch đăng tuần tới",
];

const EMPTY: ChatState = { sessionId: null, items: [] };

type Model = "sonnet" | "opus" | "haiku" | "fable" | "api";
type Effort = "low" | "medium" | "high";
const MODELS: { v: Model; label: string; hint: string }[] = [
  { v: "sonnet", label: "Sonnet", hint: "vừa đủ cho việc dựng video, tốn ít hạn mức hơn Opus" },
  { v: "opus", label: "Opus", hint: "mạnh nhất, tốn hạn mức nhất" },
  { v: "haiku", label: "Haiku", hint: "nhanh và nhẹ nhất, cho việc đơn giản" },
  { v: "fable", label: "Fable", hint: "dòng mới nhất; gói Max có hạn mức tuần riêng cho Fable" },
  { v: "api", label: "API", hint: "model qua API kiểu OpenAI, cài ở trang Hệ thống; không tra web được" },
];
const EFFORTS: { v: Effort; label: string }[] = [
  { v: "low", label: "thấp" },
  { v: "medium", label: "vừa" },
  { v: "high", label: "cao" },
];
const PREFS_KEY = "easyvideo.chat.prefs";

type Prefs = { model: Model; effort: Effort; apiModel: string | null };
const DEFAULT_PREFS: Prefs = { model: "sonnet", effort: "medium", apiModel: null };

function loadPrefs(): Prefs {
  try {
    const v = JSON.parse(window.localStorage.getItem(PREFS_KEY) ?? "{}") as {
      model?: string;
      effort?: string;
      apiModel?: unknown;
    };
    return {
      model: MODELS.some((m) => m.v === v.model) ? (v.model as Model) : "sonnet",
      effort: EFFORTS.some((e) => e.v === v.effort) ? (v.effort as Effort) : "medium",
      apiModel: typeof v.apiModel === "string" ? v.apiModel : null,
    };
  } catch {
    return DEFAULT_PREFS;
  }
}

function load(key: string): ChatState {
  try {
    const raw = window.localStorage.getItem(key);
    if (!raw) return EMPTY;
    const v = JSON.parse(raw) as ChatState;
    const run = v.run && typeof v.run.id === "string" && Number.isInteger(v.run.seen) ? v.run : null;
    return { sessionId: v.sessionId ?? null, items: Array.isArray(v.items) ? v.items.slice(-MAX_ITEMS) : [], run };
  } catch {
    return EMPTY;
  }
}

function save(key: string, s: ChatState) {
  try {
    window.localStorage.setItem(key, JSON.stringify(s));
  } catch {
    // storage full or unavailable: the chat just is not remembered
  }
}

/** The bits of markdown the assistant uses most: **bold** and `code`. Everything else stays text. */
function Rich({ text }: { text: string }) {
  return (
    <>
      {text
        .split(/(\*\*[^*\n]+\*\*|`[^`\n]+`)/)
        .map((part, i) =>
          part.startsWith("**") && part.endsWith("**") && part.length > 4 ? (
            <strong key={i}>{part.slice(2, -2)}</strong>
          ) : part.startsWith("`") && part.endsWith("`") && part.length > 2 ? (
            <code key={i}>{part.slice(1, -1)}</code>
          ) : (
            part
          ),
        )}
    </>
  );
}

function Item({ it }: { it: ChatItem }) {
  if (it.kind === "user") return <div className="chat-msg chat-user">{it.text}</div>;
  if (it.kind === "assistant")
    return (
      <div className="chat-msg chat-assistant">
        <Rich text={it.text} />
      </div>
    );
  if (it.kind === "error") return <div className="chat-msg chat-error">{it.text}</div>;
  const mark = it.ok === null ? "…" : it.ok ? "✓" : "✗";
  return (
    <div className={`chat-tool ${it.ok === false ? "failed" : ""}`} title={it.detail}>
      <span aria-hidden="true">⚙</span> <span className="mono">{it.name}</span>
      {it.detail && <span className="muted"> · {it.detail}</span>} <span aria-label={it.ok ? "xong" : ""}>{mark}</span>
    </div>
  );
}

/**
 * Chat with the assistant (the user's Claude Code, only the app's tools). Each message runs it
 * once; the conversation continues through its session id. Remembered per browser, per project.
 * Edits it makes show up in the editor by themselves (with an undo button).
 */
export default function AgentChat({ projectId, compact = false }: { projectId?: string; compact?: boolean }) {
  const key = `easyvideo.chat.${projectId ?? "all"}`;
  const [state, setState] = useState<ChatState>(EMPTY);
  const [text, setText] = useState("");
  const [running, setRunning] = useState(false);
  const [prefs, setPrefs] = useState<Prefs>(DEFAULT_PREFS);
  const setPref = (patch: Partial<Prefs>) =>
    setPrefs((p) => {
      const next = { ...p, ...patch };
      try {
        window.localStorage.setItem(PREFS_KEY, JSON.stringify(next));
      } catch {
        // not remembered
      }
      return next;
    });
  // the OpenAI-compatible API (decision 0020): offered only once it is set up on the system page
  const [apiModel, setApiModel] = useState<string | null>(null);
  useEffect(() => {
    void api.GET("/api/agent/llm").then(({ data }) => setApiModel(data?.configured ? (data.model ?? "API") : null));
  }, []);
  const model: Model = prefs.model === "api" && !apiModel ? "sonnet" : prefs.model;
  // the API's own model list, asked for once "API" is picked; the saved model is the default
  const [apiModels, setApiModels] = useState<string[] | null>(null);
  useEffect(() => {
    if (model !== "api" || apiModels) return;
    void api
      .GET("/api/agent/llm/models", { headers: { "X-EasyVideo": "chat" } })
      .then(({ data }) => setApiModels(data?.models ?? []));
  }, [model, apiModels]);
  const apiChoices = [...new Set([apiModel ?? "", ...(apiModels ?? [])].filter(Boolean))];
  const pickedApiModel = prefs.apiModel && apiChoices.includes(prefs.apiModel) ? prefs.apiModel : (apiModel ?? null);
  const abort = useRef<AbortController | null>(null);
  const stopping = useRef(false);
  const list = useRef<HTMLDivElement>(null);

  /** Show an answer as it comes in, saving after every event: the page may leave at any moment
   * (the answer goes on on the server) and follow it again from `run.seen` when it comes back. */
  async function stream(
    start: ChatState,
    go: (onEvent: (ev: ChatEvent) => void, signal: AbortSignal) => Promise<void>,
  ) {
    setRunning(true);
    stopping.current = false;
    const ctrl = new AbortController();
    abort.current = ctrl;
    let s = start;
    const show = (next: ChatState) => {
      s = next;
      setState(s);
      save(key, s);
    };
    show(s);
    try {
      await go((ev) => show(applyEvent(s, ev)), ctrl.signal);
      if (s.run) show({ ...s, run: null, items: [...s.items, { kind: "error", text: "Mất kết nối giữa chừng." }] });
    } catch (e) {
      if (ctrl.signal.aborted && !stopping.current) return; // the page left: the answer goes on
      const text = stopping.current ? "Đã dừng." : `Mất kết nối: ${String(e)}`;
      show({ ...s, run: null, items: [...s.items, { kind: "error", text }] });
    } finally {
      if (abort.current === ctrl) {
        abort.current = null;
        setRunning(false);
      }
    }
  }

  useEffect(() => {
    // read after mount: localStorage does not exist during server rendering
    const s = load(key);
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setState(s);
    setPrefs(loadPrefs());
    const run = s.run;
    if (run) void stream(s, (onEvent, signal) => followChat(run, onEvent, signal));
    // leaving only stops showing the answer; the Stop button stops the assistant
    return () => abort.current?.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  useEffect(() => {
    list.current?.scrollTo({ top: list.current.scrollHeight });
  }, [state.items.length]);

  async function stop() {
    stopping.current = true;
    if (state.run) await stopChat(state.run).catch(() => undefined);
    abort.current?.abort();
  }

  function send(message: string) {
    const m = message.trim();
    if (!m || running) return;
    setText("");
    const body = {
      message: m,
      session_id: state.sessionId,
      project_id: projectId ?? null,
      model,
      effort: prefs.effort,
      api_model: model === "api" ? pickedApiModel : null,
    };
    void stream({ ...state, run: null, items: [...state.items, { kind: "user", text: m }] }, (onEvent, signal) =>
      sendChat(body, onEvent, signal),
    );
  }

  return (
    <div className={`chat ${compact ? "compact" : ""}`}>
      <div className="chat-list" ref={list} aria-live="polite">
        {!state.items.length && (
          <div className="chat-empty">
            <p className="muted">
              Ra lệnh bằng lời. Trợ lý chỉ dùng được các thao tác của app; mọi thay đổi hoàn tác được bằng Ctrl+Z.
            </p>
            {(projectId ? SUGGESTIONS : CHANNEL_SUGGESTIONS).map((sg) => (
              <button key={sg} className="chat-suggest" onClick={() => setText(sg)}>
                {sg}
              </button>
            ))}
          </div>
        )}
        {state.items.map((it, i) => (
          <Item key={i} it={it} />
        ))}
        {running && <div className="muted chat-wait">Trợ lý đang làm…</div>}
      </div>
      <div className="chat-input">
        <textarea
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              void send(text);
            }
          }}
          rows={compact ? 3 : 2}
          placeholder="Nhắn trợ lý… (Enter gửi, Shift+Enter xuống dòng)"
          aria-label="Tin nhắn cho trợ lý"
          disabled={running}
        />
        <div className="row chat-prefs">
          <label className="row" title={MODELS.find((x) => x.v === model)?.hint}>
            Model
            <select
              value={model}
              onChange={(e) => setPref({ model: e.target.value as Model })}
              disabled={running || !!state.sessionId}
              title={
                state.sessionId
                  ? "Đổi model giữa cuộc trò chuyện làm mất bộ nhớ đệm (tốn hạn mức): bấm Trò chuyện mới trước"
                  : undefined
              }
            >
              {MODELS.filter((x) => x.v !== "api" || apiModel).map((x) => (
                <option key={x.v} value={x.v}>
                  {x.label}
                </option>
              ))}
            </select>
          </label>
          {model === "api" ? (
            <label className="row" title="Model của API (danh sách lấy từ API; mặc định là model lưu ở trang Hệ thống)">
              Model API
              <select
                value={pickedApiModel ?? ""}
                onChange={(e) => setPref({ apiModel: e.target.value })}
                disabled={running}
              >
                {apiChoices.map((m) => (
                  <option key={m} value={m}>
                    {m === apiModel ? `${m} (mặc định)` : m}
                  </option>
                ))}
              </select>
            </label>
          ) : (
            <label className="row" title="Mức suy nghĩ: thấp cho việc đơn giản (đỡ tốn hạn mức), cao cho việc khó">
              Suy nghĩ
              <select
                value={prefs.effort}
                onChange={(e) => setPref({ effort: e.target.value as Effort })}
                disabled={running}
              >
                {EFFORTS.map((x) => (
                  <option key={x.v} value={x.v}>
                    {x.label}
                  </option>
                ))}
              </select>
            </label>
          )}
        </div>
        <div className="row">
          {running ? (
            <button className="danger" onClick={() => void stop()}>
              Dừng
            </button>
          ) : (
            <button className="primary" disabled={!text.trim()} onClick={() => void send(text)}>
              Gửi
            </button>
          )}
          <button
            disabled={running || !state.items.length}
            onClick={() => {
              setState(EMPTY);
              save(key, EMPTY);
            }}
            title="Bắt đầu cuộc trò chuyện mới (trợ lý quên những gì đã nói)"
          >
            Trò chuyện mới
          </button>
        </div>
      </div>
    </div>
  );
}
