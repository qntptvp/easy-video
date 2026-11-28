import { describe, expect, it } from "vitest";

import { onHead } from "./use-timeline-events";

const ev = (version: number, actor: "user" | "agent" = "agent") => ({ version, actor, summary: null });

describe("onHead", () => {
  it("ignores the editor's own edit and the first event at connect", () => {
    expect(onHead(5, 0, ev(5, "user"))).toEqual({ reload: false, announce: false, maxSeen: 5 });
    expect(onHead(null, 0, ev(5))).toEqual({ reload: false, announce: false, maxSeen: 5 });
  });
  it("reloads on a change made elsewhere, announces only new agent versions", () => {
    expect(onHead(5, 5, ev(6))).toEqual({ reload: true, announce: true, maxSeen: 6 });
    expect(onHead(5, 5, ev(6, "user"))).toEqual({ reload: true, announce: false, maxSeen: 6 });
    // undo elsewhere back onto an older agent version: reload, but it is not news
    expect(onHead(7, 7, ev(6))).toEqual({ reload: true, announce: false, maxSeen: 7 });
  });
  it("does not announce when the stream connects to a project the agent already changed", () => {
    expect(onHead(4, 0, ev(6))).toEqual({ reload: true, announce: false, maxSeen: 6 });
  });
});
