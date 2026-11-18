import { useQuery } from "@tanstack/react-query";
import { FileText, Loader2, Send } from "lucide-react";
import { useState } from "react";

import { AgentTrace } from "@/components/AgentTrace";
import { EmptyState } from "@/components/charts";
import { Markdown } from "@/components/Markdown";
import { ReportView } from "@/components/ReportView";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useAnalysisStream } from "@/hooks/useAnalysisStream";
import { request } from "@/lib/api";
import { openFiling } from "@/lib/filings";

interface FilingDoc {
  id: number;
  title: string;
  doc_type: string;
  fiscal_year: number | null;
  quarter: number | null;
  pages: number | null;
  chunks: number;
}

const SUGGESTIONS = [
  "What did management say about deal wins?",
  "What is the outlook on margins?",
  "How is AI affecting demand?",
];

export function FilingsQA({ symbol }: { symbol: string }) {
  const [question, setQuestion] = useState("");
  const { run, start } = useAnalysisStream();
  const docs = useQuery({
    queryKey: ["filings", symbol],
    queryFn: () =>
      request<FilingDoc[]>(`/api/v1/filings/documents?symbol=${encodeURIComponent(symbol)}`),
  });

  const ask = (q: string) => {
    const text = q.trim();
    if (text.length < 3 || run.running) return;
    setQuestion(text);
    void start("/api/v1/filings/ask", { symbol, question: text });
  };

  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_280px]">
      <div className="flex min-w-0 flex-col gap-3">
        <form
          className="flex gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            ask(question);
          }}
        >
          <input
            className="bg-card h-10 flex-1 rounded-md border px-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring/50"
            placeholder={`Ask ${symbol}'s annual reports, results and concall transcripts…`}
            value={question}
            maxLength={1000}
            onChange={(e) => setQuestion(e.target.value)}
            aria-label="Question about filings"
          />
          <Button type="submit" disabled={run.running || question.trim().length < 3}>
            {run.running ? <Loader2 className="animate-spin" /> : <Send />}
          </Button>
        </form>
        <div className="flex flex-wrap gap-2">
          {SUGGESTIONS.map((s) => (
            <Button
              key={s}
              size="sm"
              variant="secondary"
              onClick={() => ask(s)}
              disabled={run.running}
            >
              {s}
            </Button>
          ))}
        </div>

        {run.report ? (
          <ReportView report={run.report} onOpenCitation={openFiling} />
        ) : run.text ? (
          <Card>
            <CardContent>
              <Markdown>{run.text}</Markdown>
            </CardContent>
          </Card>
        ) : null}
        {run.error && <p className="text-loss text-sm">{run.error}</p>}

        <Card className="gap-2">
          <CardHeader>
            <CardTitle className="text-sm">Indexed filings for {symbol}</CardTitle>
          </CardHeader>
          <CardContent>
            {docs.isPending && <div className="bg-muted h-16 animate-pulse rounded-md" />}
            {docs.isError && (
              <p className="text-muted-foreground text-sm">Filings index unavailable.</p>
            )}
            {docs.data?.length === 0 && (
              <EmptyState title="No filings indexed yet">
                Add PDFs or URLs to <code>data/filings/manifest.yaml</code> and run{" "}
                <code>python -m app.scripts.ingest_filings</code>.
              </EmptyState>
            )}
            <ul className="divide-y text-sm">
              {docs.data?.map((d) => (
                <li key={d.id} className="flex flex-wrap items-center gap-2 py-2">
                  <FileText className="text-muted-foreground size-4" />
                  <button
                    className="hover:underline"
                    onClick={() => openFiling({ doc_id: d.id, page: null })}
                  >
                    {d.title}
                  </button>
                  <Badge variant="outline">{d.doc_type.replaceAll("_", " ")}</Badge>
                  <span className="text-muted-foreground text-xs">
                    {d.pages ?? "?"} pages · {d.chunks} chunks
                  </span>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      </div>
      <AgentTrace trace={run.trace} className="h-fit" />
    </div>
  );
}
