import { useQuery } from "@tanstack/react-query";
import { Loader2, Sparkles } from "lucide-react";
import { Link } from "react-router-dom";

import { AgentTrace } from "@/components/AgentTrace";
import { BreadthBar, Change, EmptyState, StatTile } from "@/components/charts";
import { Markdown } from "@/components/Markdown";
import { ReportView } from "@/components/ReportView";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAnalysisStream } from "@/hooks/useAnalysisStream";
import { api } from "@/lib/api";
import { fmtCr, fmtNum } from "@/lib/chart";
import type { Mover } from "@/lib/types";

const INDEX_LABELS: Record<string, string> = {
  NIFTY50: "NIFTY 50",
  SENSEX: "SENSEX",
  BANKNIFTY: "BANK NIFTY",
};

function MoverList({ title, movers }: { title: string; movers: Mover[] }) {
  return (
    <div>
      <div className="text-muted-foreground mb-1 text-xs">{title}</div>
      {movers.length === 0 ? (
        <p className="text-muted-foreground text-xs">None</p>
      ) : (
        <ul className="space-y-1 text-sm">
          {movers.map((m) => (
            <li key={m.symbol} className="flex justify-between gap-2">
              <Link className="hover:underline" to={`/stocks/${encodeURIComponent(m.symbol)}`}>
                {m.symbol}
              </Link>
              <Change value={m.change_pct} />
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export default function MarketOverview() {
  const q = useQuery({
    queryKey: ["overview"],
    queryFn: api.marketOverview,
    refetchInterval: 60_000,
  });
  const { run, start } = useAnalysisStream();
  const d = q.data;

  return (
    <div className="mx-auto flex max-w-7xl flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Market Overview</h1>
          <p className="text-muted-foreground text-sm">
            {d
              ? `${new Date(d.time_ist).toLocaleString("en-IN", { timeZone: "Asia/Kolkata" })} IST`
              : "Indian indices, breadth, sectors, flows and global cues."}
            {d && (
              <Badge className="ml-2" variant={d.market_open ? "success" : "secondary"}>
                {d.market_open ? "Market open" : "Market closed"}
              </Badge>
            )}
          </p>
        </div>
        <Button
          disabled={run.running}
          onClick={() => void start("/api/v1/analyze/index", { index: "NIFTY 50" })}
        >
          {run.running ? <Loader2 className="animate-spin" /> : <Sparkles />}
          Why did NIFTY move today?
        </Button>
      </div>

      {q.isError && <EmptyState title="Overview unavailable">{q.error.message}</EmptyState>}

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        {q.isPending &&
          [0, 1, 2].map((i) => <div key={i} className="bg-muted h-24 animate-pulse rounded-xl" />)}
        {d?.indices.map((i) => (
          <StatTile
            key={i.symbol}
            label={INDEX_LABELS[i.symbol] ?? i.symbol}
            value={fmtNum(i.price)}
            sub={
              <span className="flex items-center gap-2">
                <Change value={i.change_pct} />
                <span className="text-muted-foreground">{i.trade_date}</span>
              </span>
            }
          />
        ))}
      </div>

      {d && d.global.length > 0 && (
        <div className="grid grid-cols-2 gap-3 md:grid-cols-3 lg:grid-cols-6">
          {d.global.map((g) => (
            <StatTile
              key={g.key}
              label={g.name}
              value={<span className="text-base">{fmtNum(g.price)}</span>}
              sub={<Change value={g.change_pct} />}
            />
          ))}
        </div>
      )}

      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="gap-3">
          <CardHeader>
            <CardTitle className="text-sm">NIFTY 50 breadth</CardTitle>
            <CardDescription>
              {d?.breadth?.as_of ? `Close of ${d.breadth.as_of}` : " "}
            </CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col gap-4">
            {d?.breadth ? (
              <>
                <BreadthBar
                  advances={d.breadth.advances}
                  unchanged={d.breadth.unchanged}
                  declines={d.breadth.declines}
                />
                <div className="grid grid-cols-2 gap-4">
                  <MoverList title="Top gainers" movers={d.breadth.top_gainers} />
                  <MoverList title="Top losers" movers={d.breadth.top_losers} />
                </div>
              </>
            ) : (
              <p className="text-muted-foreground text-sm">Breadth unavailable.</p>
            )}
          </CardContent>
        </Card>

        <Card className="gap-3">
          <CardHeader className="flex flex-row items-baseline justify-between">
            <CardTitle className="text-sm">Sectors today</CardTitle>
            <Link to="/sectors" className="text-xs hover:underline">
              Heatmap →
            </Link>
          </CardHeader>
          <CardContent>
            <ul className="space-y-1.5 text-sm">
              {(d?.sectors ?? []).map((s) => (
                <li key={s.sector} className="flex justify-between gap-2">
                  <span className="truncate">{s.sector}</span>
                  <Change value={s.avg_change_1d_pct} />
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>

        <Card className="gap-3">
          <CardHeader className="flex flex-row items-baseline justify-between">
            <CardTitle className="text-sm">Institutional flows</CardTitle>
            <Link to="/flows" className="text-xs hover:underline">
              Details →
            </Link>
          </CardHeader>
          <CardContent className="text-sm">
            {d?.flows && d.flows.days_available > 0 ? (
              <dl className="grid grid-cols-2 gap-y-2">
                <dt className="text-muted-foreground">FII, 5 days</dt>
                <dd className="text-right font-mono">{fmtCr(d.flows.fii_net_5d)}</dd>
                <dt className="text-muted-foreground">DII, 5 days</dt>
                <dd className="text-right font-mono">{fmtCr(d.flows.dii_net_5d)}</dd>
                <dt className="text-muted-foreground">FII streak</dt>
                <dd className="text-right">
                  {d.flows.fii_streak.direction} {d.flows.fii_streak.days}d
                </dd>
              </dl>
            ) : (
              <p className="text-muted-foreground">No FII/DII data ingested yet.</p>
            )}
          </CardContent>
        </Card>
      </div>

      {(run.running || run.report || run.text) && (
        <div className="grid gap-4 lg:grid-cols-[1fr_280px]">
          <div className="min-w-0">
            {run.report ? (
              <ReportView report={run.report} />
            ) : (
              <Card>
                <CardContent>
                  {run.text ? (
                    <Markdown>{run.text}</Markdown>
                  ) : (
                    <p className="text-muted-foreground flex items-center gap-2 text-sm">
                      <Loader2 className="size-4 animate-spin" /> Agents are gathering data…
                    </p>
                  )}
                </CardContent>
              </Card>
            )}
            {run.error && <p className="text-loss mt-2 text-sm">{run.error}</p>}
          </div>
          <AgentTrace trace={run.trace} className="h-fit" />
        </div>
      )}
    </div>
  );
}
