"use client";

import { useEffect, useRef, useState } from "react";

import { applyEvent, MAX_ITEMS, sendChat, type ChatItem, type ChatState } from "@/lib/agent-chat";

const SUGGESTIONS = [
  "Bỏ các đoạn nói hỏng, nói lại",
  "Sửa chữ phụ đề theo ngữ cảnh",
  "Chọn 3 đoạn hay làm Shorts",
  "Viết tiêu đề, mô tả và chapter YouTube",
  "Video này không có tiếng: xem hình rồi viết lời thành phụ đề",
];

const EMPTY: ChatState = { sessionId: null, items: [] };

type Model = "sonnet" | "opus" | "haiku" | "fable";
type Effort = "low" | "medium" | "high";
const MODELS: { v: Model; label: string; hint: string }[] = [
  { v: "sonnet", label: "Sonnet", hint: "vừa đủ cho việc dựng video, tốn ít hạn mức hơn Opus" },
  { v: "opus", label: "Opus", hint: "mạnh nhất, tốn hạn mức nhất" },
  { v: "haiku", label: "Haiku", hint: "nhanh và nhẹ nhất, cho việc đơn giản" },
  { v: "fable", label: "Fable", hint: "dòng mới nhất; gói Max có hạn mức tuần riêng cho Fable" },
];
const EFFORTS: { v: Effort; label: string }[] = [
  { v: "low", label: "thấp" },
  { v: "medium", label: "vừa" },
  { v: "high", label: "cao" },
];
const PREFS_KEY = "easyvideo.chat.prefs";

function loadPrefs(): { model: Model; effort: Effort } {
  try {
    const v = JSON.parse(window.localStorage.getItem(PREFS_KEY) ?? "{}") as { model?: string; effort?: string };
    return {
      model: MODELS.some((m) => m.v === v.model) ? (v.model as Model) : "sonnet",
      effort: EFFORTS.some((e) => e.v === v.effort) ? (v.effort as Effort) : "medium",
    };
  } catch {
    return { model: "sonnet", effort: "medium" };
  }
}

function load(key: string): ChatState {
  try {
    const raw = window.localStorage.getItem(key);
    if (!raw) return EMPTY;
    const v = JSON.parse(raw) as ChatState;
    return { sessionId: v.sessionId ?? null, items: Array.isArray(v.items) ? v.items.slice(-MAX_ITEMS) : [] };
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
  const [prefs, setPrefs] = useState<{ model: Model; effort: Effort }>({ model: "sonnet", effort: "medium" });
  const setPref = (patch: Partial<{ model: Model; effort: Effort }>) =>
    setPrefs((p) => {
      const next = { ...p, ...patch };
      try {
        window.localStorage.setItem(PREFS_KEY, JSON.stringify(next));
      } catch {
        // not remembered
      }
      return next;
    });
  const abort = useRef<AbortController | null>(null);
  const list = useRef<HTMLDivElement>(null);

  useEffect(() => {
    // read after mount: localStorage does not exist during server rendering
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setState(load(key));
    setPrefs(loadPrefs());
  }, [key]);
  useEffect(() => {
    list.current?.scrollTo({ top: list.current.scrollHeight });
  }, [state.items.length]);
  useEffect(() => () => abort.current?.abort(), []);

  async function send(message: string) {
    const m = message.trim();
    if (!m || running) return;
    setText("");
    setRunning(true);
    const ctrl = new AbortController();
    abort.current = ctrl;
    let s: ChatState = { ...state, items: [...state.items, { kind: "user", text: m }] };
    setState(s);
    try {
      await sendChat(
        { message: m, session_id: s.sessionId, project_id: projectId ?? null, ...prefs },
        (ev) => {
          s = applyEvent(s, ev);
          setState(s);
        },
        ctrl.signal,
      );
    } catch (e) {
      const stopped = ctrl.signal.aborted;
      s = { ...s, items: [...s.items, { kind: "error", text: stopped ? "Đã dừng." : `Mất kết nối: ${String(e)}` }] };
      setState(s);
    } finally {
      save(key, s);
      setRunning(false);
      abort.current = null;
    }
  }

  return (
    <div className={`chat ${compact ? "compact" : ""}`}>
      <div className="chat-list" ref={list} aria-live="polite">
        {!state.items.length && (
          <div className="chat-empty">
            <p className="muted">
              Ra lệnh bằng lời. Trợ lý chỉ dùng được các thao tác của app; mọi thay đổi hoàn tác được bằng Ctrl+Z.
            </p>
            {SUGGESTIONS.map((sg) => (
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
          <label className="row" title={MODELS.find((x) => x.v === prefs.model)?.hint}>
            Model
            <select
              value={prefs.model}
              onChange={(e) => setPref({ model: e.target.value as Model })}
              disabled={running || !!state.sessionId}
              title={
                state.sessionId
                  ? "Đổi model giữa cuộc trò chuyện làm mất bộ nhớ đệm (tốn hạn mức): bấm Trò chuyện mới trước"
                  : undefined
              }
            >
              {MODELS.map((x) => (
                <option key={x.v} value={x.v}>
                  {x.label}
                </option>
              ))}
            </select>
          </label>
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
        </div>
        <div className="row">
          {running ? (
            <button className="danger" onClick={() => abort.current?.abort()}>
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
