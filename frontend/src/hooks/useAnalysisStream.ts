import { useCallback, useRef, useState } from "react";

import { streamSSE } from "@/lib/sse";
import type { AgentStatus, AgentTraceItem, Report } from "@/lib/types";

export interface Routed {
  intent: string;
  entities: { symbols?: string[]; sector?: string | null; index?: string | null; notes?: string[] };
}

export interface AnalysisRun {
  running: boolean;
  trace: AgentTraceItem[];
  text: string;
  report: Report | null;
  routed: Routed | null;
  error: string | null;
  threadId: string | null;
  usage: Record<string, unknown> | null;
}

const initial: AnalysisRun = {
  running: false,
  trace: [],
  text: "",
  report: null,
  routed: null,
  error: null,
  threadId: null,
  usage: null,
};

function upsert(trace: AgentTraceItem[], item: AgentTraceItem): AgentTraceItem[] {
  const i = trace.findIndex((t) => t.agent === item.agent);
  if (i < 0) return [...trace, item];
  const next = trace.slice();
  next[i] = { ...next[i], ...item };
  return next;
}

/** Runs one streamed analysis and exposes live trace / tokens / final report. */
export function useAnalysisStream() {
  const [run, setRun] = useState<AnalysisRun>(initial);
  const abortRef = useRef<AbortController | null>(null);

  const start = useCallback(async (path: string, body: Record<string, unknown>) => {
    abortRef.current?.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    setRun({ ...initial, running: true, threadId: (body.thread_id as string) ?? null });
    try {
      await streamSSE(
        path,
        body,
        ({ event, data }) => {
          const d = data as Record<string, unknown>;
          setRun((r) => {
            switch (event) {
              case "run_started":
                return { ...r, threadId: d.thread_id as string };
              case "routed":
                return { ...r, routed: d as unknown as Routed };
              case "plan":
                return {
                  ...r,
                  trace: (d.plan as string[]).reduce(
                    (t, agent) =>
                      t.some((x) => x.agent === agent) ? t : [...t, { agent, status: "pending" }],
                    r.trace,
                  ),
                };
              case "agent_started":
                return {
                  ...r,
                  trace: upsert(r.trace, { agent: d.agent as string, status: "running" }),
                };
              case "agent_finished":
                return {
                  ...r,
                  trace: upsert(r.trace, {
                    agent: d.agent as string,
                    status: d.status as AgentStatus,
                    durationMs: d.duration_ms as number | null,
                  }),
                };
              case "token":
                return { ...r, text: r.text + (d.text as string) };
              case "revision":
                return { ...r, text: "" };
              case "report":
                return { ...r, report: d as unknown as Report };
              case "error":
                return { ...r, error: d.message as string };
              case "done":
                return {
                  ...r,
                  running: false,
                  usage: (d.usage as Record<string, unknown>) ?? null,
                };
              default:
                return r;
            }
          });
        },
        ctrl.signal,
      );
    } catch (e) {
      if ((e as Error).name !== "AbortError") {
        setRun((r) => ({ ...r, error: (e as Error).message }));
      }
    } finally {
      setRun((r) => ({ ...r, running: false }));
    }
  }, []);

  const cancel = useCallback(() => abortRef.current?.abort(), []);
  const reset = useCallback(() => setRun(initial), []);
  return { run, start, cancel, reset };
}
