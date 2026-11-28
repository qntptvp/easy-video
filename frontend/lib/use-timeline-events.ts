"use client";

import { useEffect, useRef } from "react";

import { timelineEventsUrl, type Schemas } from "./api";

export type HeadEvent = Schemas["TimelineHeadEvent"];

/**
 * What the editor does when the project's head version changes on the server.
 * - its own edit (same version as shown): nothing;
 * - any other change (the agent, another tab, an undo elsewhere): reload the timeline;
 * - and announce it when the agent made a NEW version (higher than any seen): an undo that
 *   lands on an older agent version is not news.
 */
export function onHead(
  shownVersion: number | null,
  maxSeen: number,
  ev: HeadEvent,
): { reload: boolean; announce: boolean; maxSeen: number } {
  const next = Math.max(maxSeen, ev.version);
  if (shownVersion === null || ev.version === shownVersion) return { reload: false, announce: false, maxSeen: next };
  return { reload: true, announce: ev.actor === "agent" && ev.version > maxSeen && maxSeen > 0, maxSeen: next };
}

/** Subscribe to the project's SSE head stream (one event at connect, then on every change). */
export function useTimelineEvents(projectId: string, onEvent: (ev: HeadEvent) => void): void {
  const handler = useRef(onEvent);
  useEffect(() => {
    handler.current = onEvent;
  }, [onEvent]);

  useEffect(() => {
    const es = new EventSource(timelineEventsUrl(projectId));
    const listener = (e: MessageEvent<string>) => handler.current(JSON.parse(e.data) as HeadEvent);
    es.addEventListener("head", listener);
    return () => {
      es.removeEventListener("head", listener);
      es.close();
    };
  }, [projectId]);
}
