import { Loader2, Plus, Send, Square } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { AgentTrace } from "@/components/AgentTrace";
import { Markdown } from "@/components/Markdown";
import { ReportView } from "@/components/ReportView";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { useAnalysisStream } from "@/hooks/useAnalysisStream";
import type { Report } from "@/lib/types";

const SUGGESTIONS = [
  "Analyse TCS",
  "Why did NIFTY move today?",
  "How is the IT sector doing?",
  "What are FIIs doing this month?",
  "What did TCS management say about deal wins?",
];

interface Turn {
  question: string;
  report: Report | null;
  error: string | null;
}

function newThreadId() {
  return typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `t-${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

export default function AiChat() {
  const { run, start, cancel, reset } = useAnalysisStream();
  const [threadId, setThreadId] = useState(newThreadId);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [current, setCurrent] = useState<string | null>(null);
  const [input, setInput] = useState("");
  const bottomRef = useRef<HTMLDivElement>(null);

  // When a run finishes, move it into the transcript.
  useEffect(() => {
    if (current && !run.running && (run.report || run.error)) {
      setTurns((t) => [...t, { question: current, report: run.report, error: run.error }]);
      setCurrent(null);
    }
  }, [current, run.running, run.report, run.error]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [turns.length, run.text.length]);

  const ask = (text: string) => {
    const q = text.trim();
    if (!q || run.running) return;
    setCurrent(q);
    setInput("");
    void start("/api/v1/chat", { message: q, thread_id: threadId });
  };

  const newChat = () => {
    cancel();
    reset();
    setTurns([]);
    setCurrent(null);
    setThreadId(newThreadId());
  };

  return (
    <div className="mx-auto grid max-w-7xl gap-4 lg:grid-cols-[1fr_280px]">
      <div className="flex min-w-0 flex-col gap-4">
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight">AI Chat</h1>
            <p className="text-muted-foreground text-sm">
              Ask about NSE stocks, sectors, indices, flows or filings.
            </p>
          </div>
          <Button variant="outline" size="sm" onClick={newChat}>
            <Plus /> New chat
          </Button>
        </div>

        {turns.length === 0 && !current && (
          <div className="flex flex-wrap gap-2">
            {SUGGESTIONS.map((s) => (
              <Button key={s} variant="secondary" size="sm" onClick={() => ask(s)}>
                {s}
              </Button>
            ))}
          </div>
        )}

        {turns.map((t, i) => (
          <div key={i} className="flex flex-col gap-2">
            <div className="bg-primary text-primary-foreground self-end rounded-lg px-3 py-2 text-sm">
              {t.question}
            </div>
            {t.report ? (
              <ReportView report={t.report} />
            ) : (
              <p className="text-loss text-sm">{t.error ?? "No report."}</p>
            )}
          </div>
        ))}

        {current && (
          <div className="flex flex-col gap-2">
            <div className="bg-primary text-primary-foreground self-end rounded-lg px-3 py-2 text-sm">
              {current}
            </div>
            {run.report ? (
              <ReportView report={run.report} />
            ) : (
              <Card>
                <CardContent className="text-sm">
                  {run.routed && (
                    <p className="text-muted-foreground mb-2 text-xs">
                      Intent: {run.routed.intent.replaceAll("_", " ")}
                      {run.routed.entities.symbols?.length
                        ? ` · ${run.routed.entities.symbols.join(", ")}`
                        : ""}
                    </p>
                  )}
                  {run.text ? (
                    <Markdown>{run.text}</Markdown>
                  ) : (
                    <p className="text-muted-foreground flex items-center gap-2">
                      <Loader2 className="size-4 animate-spin" /> Agents are gathering data…
                    </p>
                  )}
                  {run.error && <p className="text-loss mt-2">{run.error}</p>}
                </CardContent>
              </Card>
            )}
          </div>
        )}
        <div ref={bottomRef} />

        <form
          className="bg-background sticky bottom-0 flex gap-2 py-2"
          onSubmit={(e) => {
            e.preventDefault();
            ask(input);
          }}
        >
          <input
            className="bg-card h-10 flex-1 rounded-md border px-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring/50"
            placeholder="e.g. Is Reliance above its 200-day EMA?"
            value={input}
            maxLength={2000}
            onChange={(e) => setInput(e.target.value)}
            aria-label="Message"
          />
          {run.running ? (
            <Button type="button" variant="outline" onClick={cancel} aria-label="Stop">
              <Square />
            </Button>
          ) : (
            <Button type="submit" disabled={!input.trim()} aria-label="Send">
              <Send />
            </Button>
          )}
        </form>
      </div>

      <AgentTrace trace={run.trace} className="h-fit lg:sticky lg:top-4" />
    </div>
  );
}
