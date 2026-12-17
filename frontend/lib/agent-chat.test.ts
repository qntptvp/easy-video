import { describe, expect, it } from "vitest";

import { applyEvent, parseSse, type ChatEvent, type ChatState } from "./agent-chat";

const ev = (e: Partial<ChatEvent> & { type: ChatEvent["type"] }) => e as ChatEvent;

describe("agent chat", () => {
  it("parses complete SSE events and keeps the unfinished rest", () => {
    const { events, rest } = parseSse('data: {"type":"text","text":"a"}\n\ndata: {"type":"te');
    expect(events).toEqual([{ type: "text", text: "a" }]);
    expect(rest).toBe('data: {"type":"te');
    expect(parseSse(rest + 'xt","text":"b"}\n\n').events).toEqual([{ type: "text", text: "b" }]);
    expect(parseSse("data: {broken\n\n").events).toEqual([]);
  });

  it("folds tool results into their tool line and keeps the session", () => {
    let s: ChatState = { sessionId: null, items: [{ kind: "user", text: "cắt đi" }] };
    s = applyEvent(s, ev({ type: "session", session_id: "abc" }));
    s = applyEvent(s, ev({ type: "tool", id: "t1", name: "apply_ops", detail: "Cắt 2 đoạn" }));
    s = applyEvent(s, ev({ type: "tool_result", id: "t1", ok: true }));
    s = applyEvent(s, ev({ type: "text", text: "Xong" }));
    s = applyEvent(s, ev({ type: "done", session_id: "abc", is_error: false, result: "Xong" }));
    expect(s.sessionId).toBe("abc");
    expect(s.items).toEqual([
      { kind: "user", text: "cắt đi" },
      { kind: "tool", id: "t1", name: "apply_ops", detail: "Cắt 2 đoạn", ok: true },
      { kind: "assistant", text: "Xong" },
    ]);
    const failed = applyEvent(s, ev({ type: "done", is_error: true, result: "hết hạn mức" }));
    expect(failed.items.at(-1)).toEqual({ kind: "error", text: "hết hạn mức" });
  });

  it("counts the events of a run so a page that comes back can follow it from there", () => {
    let s: ChatState = { sessionId: null, items: [{ kind: "user", text: "dựng đi" }] };
    s = applyEvent(s, ev({ type: "run", run_id: "r1" }));
    expect(s.run).toEqual({ id: "r1", seen: 0 });
    s = applyEvent(s, ev({ type: "session", session_id: "abc" }));
    s = applyEvent(s, ev({ type: "text", text: "Đang làm" }));
    expect(s.run).toEqual({ id: "r1", seen: 2 });
    s = applyEvent(s, ev({ type: "done", session_id: "abc", is_error: false }));
    expect(s.run).toBeNull(); // finished: nothing to follow
    expect(s.items.at(-1)).toEqual({ kind: "assistant", text: "Đang làm" });
  });
});
