"use client";

import { useEffect, useRef } from "react";

import { jobEventsUrl, type Job } from "./api";

/** Subscribe to the backend's SSE job stream. The browser reconnects automatically. */
export function useJobEvents(onJob: (job: Job) => void): void {
  const handler = useRef(onJob);
  useEffect(() => {
    handler.current = onJob;
  }, [onJob]);

  useEffect(() => {
    const es = new EventSource(jobEventsUrl());
    const listener = (e: MessageEvent<string>) => handler.current(JSON.parse(e.data) as Job);
    es.addEventListener("job", listener);
    return () => {
      es.removeEventListener("job", listener);
      es.close();
    };
  }, []);
}

export const isTerminal = (j: Job) => j.status === "succeeded" || j.status === "failed" || j.status === "cancelled";
