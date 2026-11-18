import { useQuery } from "@tanstack/react-query";
import { Loader2, Sparkles } from "lucide-react";
import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";

import { AgentTrace } from "@/components/AgentTrace";
import { CandleChart } from "@/components/CandleChart";
import { FilingsQA } from "@/components/FilingsQA";
import { Markdown } from "@/components/Markdown";
import { ReportView } from "@/components/ReportView";
import { SymbolSearch } from "@/components/SymbolSearch";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useAnalysisStream } from "@/hooks/useAnalysisStream";
import { api } from "@/lib/api";
import { openFiling } from "@/lib/filings";
import { cn } from "@/lib/utils";

const RANGES = [
  { label: "3M", days: 92 },
  { label: "6M", days: 183 },
  { label: "1Y", days: 365 },
  { label: "2Y", days: 730 },
];

function QuoteHeader({ symbol }: { symbol: string }) {
  const { data } = useQuery({ queryKey: ["quote", symbol], queryFn: () => api.quote(symbol) });
  if (!data) return null;
  const up = (data.change_pct ?? 0) >= 0;
  return (
    <div className="flex items-baseline gap-3">
      <span className="font-mono text-2xl tabular-nums">
        ₹{data.price.toLocaleString("en-IN", { maximumFractionDigits: 2 })}
      </span>
      {data.change_pct != null && (
        <span className={cn("font-mono text-sm tabular-nums", up ? "text-gain" : "text-loss")}>
          {up ? "+" : ""}
          {data.change?.toFixed(2)} ({up ? "+" : ""}
          {data.change_pct.toFixed(2)}%)
        </span>
      )}
      <span className="text-muted-foreground text-xs">as of {data.trade_date}</span>
    </div>
  );
}

export default function StockDetail() {
  const { symbol: param } = useParams<{ symbol?: string }>();
  const symbol = param?.toUpperCase();
  const navigate = useNavigate();
  const [days, setDays] = useState(365);
  const { run, start } = useAnalysisStream();
  const [tab, setTab] = useState<"analysis" | "filings">("analysis");

  const ohlcv = useQuery({
    queryKey: ["ohlcv", symbol, days],
    queryFn: () => api.ohlcv(symbol!, days),
    enabled: !!symbol,
  });

  return (
    <div className="mx-auto flex max-w-7xl flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">{symbol ?? "Stock Detail"}</h1>
          {symbol ? (
            <QuoteHeader symbol={symbol} />
          ) : (
            <p className="text-muted-foreground text-sm">
              Pick a stock to see its chart and AI analysis.
            </p>
          )}
        </div>
        <SymbolSearch
          className="w-full sm:w-80"
          onSelect={(s) => navigate(`/stocks/${encodeURIComponent(s)}`)}
        />
      </div>

      {symbol && (
        <>
          <Card className="gap-2">
            <CardHeader className="flex flex-row items-center justify-between">
              <CardTitle className="text-sm">Price · EMA 20 / 50 / 200</CardTitle>
              <div className="flex gap-1">
                {RANGES.map((r) => (
                  <Button
                    key={r.label}
                    size="sm"
                    variant={days === r.days ? "secondary" : "ghost"}
                    onClick={() => setDays(r.days)}
                  >
                    {r.label}
                  </Button>
                ))}
              </div>
            </CardHeader>
            <CardContent>
              {ohlcv.isPending && <div className="bg-muted h-[380px] animate-pulse rounded-md" />}
              {ohlcv.isError && (
                <p className="text-loss text-sm">Chart unavailable: {ohlcv.error.message}</p>
              )}
              {ohlcv.data && <CandleChart bars={ohlcv.data.bars} />}
            </CardContent>
          </Card>

          <div role="tablist" aria-label="Stock views" className="flex gap-1 border-b">
            {(
              [
                ["analysis", "AI analysis"],
                ["filings", "Filings Q&A"],
              ] as const
            ).map(([key, label]) => (
              <button
                key={key}
                role="tab"
                aria-selected={tab === key}
                className={cn(
                  "-mb-px border-b-2 px-3 py-2 text-sm",
                  tab === key
                    ? "border-primary font-medium"
                    : "text-muted-foreground border-transparent hover:text-foreground",
                )}
                onClick={() => setTab(key)}
              >
                {label}
              </button>
            ))}
          </div>

          {tab === "filings" ? (
            <FilingsQA key={symbol} symbol={symbol} />
          ) : (
            <div className="grid gap-4 lg:grid-cols-[1fr_280px]">
              <div className="flex min-w-0 flex-col gap-3">
                <div>
                  <Button
                    disabled={run.running}
                    onClick={() => void start("/api/v1/analyze/stock", { symbol })}
                  >
                    {run.running ? <Loader2 className="animate-spin" /> : <Sparkles />}
                    {run.running ? "Analysing…" : `Run AI analysis of ${symbol}`}
                  </Button>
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
              </div>
              <AgentTrace trace={run.trace} className="h-fit" />
            </div>
          )}
        </>
      )}
    </div>
  );
}
