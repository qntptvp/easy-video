import { API_URL, type Schemas } from "./api";

export type ChatEvent = Schemas["AgentChatEvent"];

/** What the chat shows, in order. Tool calls are folded into one line with their result. */
export type ChatItem =
  | { kind: "user"; text: string }
  | { kind: "assistant"; text: string }
  | { kind: "tool"; id: string; name: string; detail: string; ok: boolean | null }
  | { kind: "error"; text: string };

export type ChatState = { sessionId: string | null; items: ChatItem[] };

export const MAX_ITEMS = 300;

/** Split an SSE text buffer into complete `data:` payloads; returns them and the unfinished rest. */
export function parseSse(buffer: string): { events: ChatEvent[]; rest: string } {
  const parts = buffer.split("\n\n");
  const rest = parts.pop() ?? "";
  const events: ChatEvent[] = [];
  for (const part of parts) {
    const data = part
      .split("\n")
      .filter((l) => l.startsWith("data: "))
      .map((l) => l.slice(6))
      .join("\n");
    if (!data) continue;
    try {
      events.push(JSON.parse(data) as ChatEvent);
    } catch {
      // a broken line is skipped, the rest of the answer still shows
    }
  }
  return { events, rest };
}

/** Apply one event of the answer to the chat. */
export function applyEvent(s: ChatState, ev: ChatEvent): ChatState {
  const items = [...s.items];
  switch (ev.type) {
    case "session":
      return { ...s, sessionId: ev.session_id ?? s.sessionId };
    case "text":
      items.push({ kind: "assistant", text: ev.text ?? "" });
      break;
    case "tool":
      items.push({ kind: "tool", id: ev.id ?? "", name: ev.name ?? "", detail: ev.detail ?? "", ok: null });
      break;
    case "tool_result": {
      const i = items.findLastIndex((it) => it.kind === "tool" && it.id === ev.id);
      if (i >= 0) items[i] = { ...(items[i] as Extract<ChatItem, { kind: "tool" }>), ok: !!ev.ok };
      break;
    }
    case "done":
      if (ev.is_error) items.push({ kind: "error", text: ev.result || "Trợ lý báo lỗi." });
      return { sessionId: ev.session_id ?? s.sessionId, items: items.slice(-MAX_ITEMS) };
    case "error":
      items.push({ kind: "error", text: ev.message ?? "Lỗi không rõ." });
      break;
  }
  return { ...s, items: items.slice(-MAX_ITEMS) };
}

/** Send one message; calls `onEvent` for every event of the answer. Abort with `signal`. */
export async function sendChat(
  body: Schemas["AgentChatIn"],
  onEvent: (ev: ChatEvent) => void,
  signal: AbortSignal,
): Promise<void> {
  const res = await fetch(`${API_URL}/api/agent/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-EasyVideo": "chat" },
    body: JSON.stringify(body),
    signal,
  });
  if (!res.ok || !res.body) {
    let msg = `${res.status}`;
    try {
      const j = (await res.json()) as { detail?: unknown };
      msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail);
    } catch {
      // not JSON
    }
    onEvent({ type: "error", message: `Không gửi được: ${msg}` } as ChatEvent);
    return;
  }
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    const parsed = parseSse(buffer + value);
    buffer = parsed.rest;
    parsed.events.forEach(onEvent);
  }
}
