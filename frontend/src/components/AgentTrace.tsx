import { CheckCircle2, CircleDashed, Loader2, MinusCircle, RotateCcw, XCircle } from "lucide-react";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { AgentStatus, AgentTraceItem } from "@/lib/types";
import { cn } from "@/lib/utils";

const LABELS: Record<string, string> = {
  router: "Intent & entity router",
  supervisor: "Supervisor",
  market_data: "Market data",
  technical: "Technical analysis",
  fundamental: "Fundamentals",
  quarterly_results: "Quarterly results",
  sector: "Sector",
  india_news: "India news",
  global_macro: "Global macro",
  fii_dii_flow: "FII / DII flows",
  geo_risk: "Geopolitical risk",
  sentiment: "Sentiment",
  filings_rag: "Filings RAG",
  risk_scorer: "Risk scorer",
  synthesizer: "Report synthesizer",
  guardrail: "Fact-check & guardrail",
  alert: "Alert builder",
};

function StatusIcon({ status }: { status: AgentStatus }) {
  const cls = "size-4 shrink-0";
  switch (status) {
    case "running":
      return <Loader2 className={cn(cls, "animate-spin text-blue-500")} />;
    case "ok":
      return <CheckCircle2 className={cn(cls, "text-gain")} />;
    case "failed":
      return <XCircle className={cn(cls, "text-loss")} />;
    case "skipped":
      return <MinusCircle className={cn(cls, "text-muted-foreground")} />;
    case "revise":
      return <RotateCcw className={cn(cls, "text-amber-500")} />;
    default:
      return <CircleDashed className={cn(cls, "text-muted-foreground")} />;
  }
}

export function AgentTrace({ trace, className }: { trace: AgentTraceItem[]; className?: string }) {
  return (
    <Card className={cn("gap-3 py-4", className)}>
      <CardHeader className="px-4">
        <CardTitle className="text-sm">Agent trace</CardTitle>
      </CardHeader>
      <CardContent className="px-4">
        {trace.length === 0 ? (
          <p className="text-muted-foreground text-xs">Agents appear here as they run.</p>
        ) : (
          <ol className="flex flex-col gap-2" aria-live="polite">
            {trace.map((t) => (
              <li key={t.agent} className="flex items-center gap-2 text-sm">
                <StatusIcon status={t.status} />
                <span className="min-w-0 flex-1 truncate">{LABELS[t.agent] ?? t.agent}</span>
                <span className="text-muted-foreground font-mono text-xs tabular-nums">
                  {t.durationMs != null ? `${(t.durationMs / 1000).toFixed(1)}s` : t.status}
                </span>
              </li>
            ))}
          </ol>
        )}
      </CardContent>
    </Card>
  );
}
