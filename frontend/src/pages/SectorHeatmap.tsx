import { useQuery } from "@tanstack/react-query";
import { Loader2, Sparkles, Table2 } from "lucide-react";
import { useMemo, useState } from "react";
import { ResponsiveContainer, Tooltip, Treemap } from "recharts";
import { useNavigate } from "react-router-dom";

import { AgentTrace } from "@/components/AgentTrace";
import { Change, DivergingLegend, EmptyState } from "@/components/charts";
import { ReportView } from "@/components/ReportView";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useAnalysisStream } from "@/hooks/useAnalysisStream";
import { useThemeKey } from "@/hooks/useThemeKey";
import { api } from "@/lib/api";
import { divergingColor, divergingPalette, fmtPct, inkOn } from "@/lib/chart";
import type { SectorStats } from "@/lib/types";

type Period = "1d" | "1w" | "1m";
const PERIODS: { key: Period; label: string; domain: number }[] = [
  { key: "1d", label: "1 day", domain: 3 },
  { key: "1w", label: "1 week", domain: 6 },
  { key: "1m", label: "1 month", domain: 10 },
];

const sectorChange = (s: SectorStats, p: Period) => s[`avg_change_${p}_pct`];

interface TileProps {
  x?: number;
  y?: number;
  width?: number;
  height?: number;
  name?: string;
  change?: number | null;
  fill?: string;
  selected?: boolean;
}

function Tile({
  x = 0,
  y = 0,
  width = 0,
  height = 0,
  name,
  change,
  fill = "#ccc",
  selected,
}: TileProps) {
  const ink = inkOn(fill);
  const roomy = width > 70 && height > 36;
  return (
    <g style={{ cursor: "pointer" }}>
      <rect
        x={x}
        y={y}
        width={width}
        height={height}
        rx={4}
        fill={fill}
        stroke={selected ? "var(--foreground)" : "var(--chart-surface)"}
        strokeWidth={selected ? 2 : 2}
      />
      {roomy && (
        <>
          <text x={x + 8} y={y + 18} fill={ink} fontSize={12} fontWeight={600}>
            {name && name.length * 7 > width - 12
              ? `${name.slice(0, Math.floor((width - 16) / 7))}…`
              : name}
          </text>
          <text x={x + 8} y={y + 34} fill={ink} fontSize={11} fontFamily="ui-monospace, monospace">
            {fmtPct(change ?? null)}
          </text>
        </>
      )}
    </g>
  );
}

export default function SectorHeatmap() {
  const themeKey = useThemeKey();
  const navigate = useNavigate();
  const [period, setPeriod] = useState<Period>("1d");
  const [selected, setSelected] = useState<string | null>(null);
  const [showTable, setShowTable] = useState(false);
  const { run, start } = useAnalysisStream();
  const q = useQuery({ queryKey: ["heatmap"], queryFn: api.sectorHeatmap, staleTime: 60_000 });
  const domain = PERIODS.find((p) => p.key === period)!.domain;

  const data = useMemo(() => {
    void themeKey; // recompute colors on theme change
    const pal = divergingPalette();
    return (q.data?.sectors ?? []).map((s) => {
      const change = sectorChange(s, period);
      return {
        name: s.sector,
        size: s.members.length,
        change,
        fill: divergingColor(change, domain, pal),
        selected: s.sector === selected,
      };
    });
  }, [q.data, period, domain, selected, themeKey]);

  const sector = q.data?.sectors.find((s) => s.sector === selected) ?? null;
  const pal = useMemo(() => {
    void themeKey;
    return divergingPalette();
  }, [themeKey]);
  const indexAvg = q.data?.[`index_avg_change_${period}_pct`];

  return (
    <div className="mx-auto flex max-w-7xl flex-col gap-4">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Sector Heatmap</h1>
        <p className="text-muted-foreground text-sm">
          NIFTY 50 sectors · tile size = number of constituents · colour = equal-weighted change.
        </p>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        {PERIODS.map((p) => (
          <Button
            key={p.key}
            size="sm"
            variant={period === p.key ? "secondary" : "ghost"}
            onClick={() => setPeriod(p.key)}
          >
            {p.label}
          </Button>
        ))}
        <div className="ml-auto flex items-center gap-3">
          <DivergingLegend domain={domain} />
          <Button size="sm" variant="ghost" onClick={() => setShowTable((v) => !v)}>
            <Table2 /> {showTable ? "Hide" : "Table"}
          </Button>
        </div>
      </div>

      <Card className="gap-2">
        <CardHeader>
          <CardTitle className="text-sm">
            Equal-weighted NIFTY 50 average: <Change value={indexAvg} />
          </CardTitle>
          <CardDescription>
            {q.data?.as_of ? `Close of ${q.data.as_of}` : " "}
            {q.data?.missing.length ? ` · ${q.data.missing.length} constituents without data` : ""}
          </CardDescription>
        </CardHeader>
        <CardContent>
          {q.isPending && <div className="bg-muted h-[420px] animate-pulse rounded-md" />}
          {q.isError && <EmptyState title="Heatmap unavailable">{q.error.message}</EmptyState>}
          {q.data && data.length === 0 && <EmptyState title="No sector data yet" />}
          {data.length > 0 && (
            <div className="h-[420px]">
              <ResponsiveContainer width="100%" height="100%">
                <Treemap
                  data={data}
                  dataKey="size"
                  isAnimationActive={false}
                  content={<Tile />}
                  onClick={(node: { name?: string }) => node?.name && setSelected(node.name)}
                >
                  <Tooltip
                    content={({ payload }) => {
                      const d = payload?.[0]?.payload as (typeof data)[number] | undefined;
                      if (!d) return null;
                      return (
                        <div className="bg-card rounded-md border px-3 py-2 text-xs shadow-md">
                          <div className="font-mono text-sm font-semibold">{fmtPct(d.change)}</div>
                          <div className="text-muted-foreground">
                            {d.name} · {d.size} stocks
                          </div>
                        </div>
                      );
                    }}
                  />
                </Treemap>
              </ResponsiveContainer>
            </div>
          )}
        </CardContent>
      </Card>

      {showTable && q.data && (
        <Card>
          <CardContent className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="text-muted-foreground text-xs">
                <tr>
                  <th className="py-1.5">Sector</th>
                  <th className="py-1.5 text-right">1D</th>
                  <th className="py-1.5 text-right">1W</th>
                  <th className="py-1.5 text-right">1M</th>
                  <th className="py-1.5 text-right">Adv / Dec</th>
                </tr>
              </thead>
              <tbody>
                {q.data.sectors.map((s) => (
                  <tr key={s.sector} className="border-t">
                    <td className="py-1.5">{s.sector}</td>
                    <td className="py-1.5 text-right">
                      <Change value={s.avg_change_1d_pct} />
                    </td>
                    <td className="py-1.5 text-right">
                      <Change value={s.avg_change_1w_pct} />
                    </td>
                    <td className="py-1.5 text-right">
                      <Change value={s.avg_change_1m_pct} />
                    </td>
                    <td className="py-1.5 text-right font-mono">
                      {s.advances_1d} / {s.declines_1d}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </CardContent>
        </Card>
      )}

      {sector && (
        <div className="grid gap-4 lg:grid-cols-[1fr_280px]">
          <div className="flex min-w-0 flex-col gap-3">
            <Card>
              <CardHeader className="flex flex-row items-center justify-between gap-2">
                <div>
                  <CardTitle className="text-base">{sector.sector}</CardTitle>
                  <CardDescription>
                    {sector.members.length} constituents · sector{" "}
                    <Change value={sectorChange(sector, period)} />
                  </CardDescription>
                </div>
                <Button
                  size="sm"
                  disabled={run.running}
                  onClick={() => void start("/api/v1/analyze/sector", { sector: sector.sector })}
                >
                  {run.running ? <Loader2 className="animate-spin" /> : <Sparkles />}
                  Analyse sector
                </Button>
              </CardHeader>
              <CardContent>
                <div className="grid grid-cols-2 gap-[2px] sm:grid-cols-3 md:grid-cols-4">
                  {sector.members.map((m) => {
                    const v = m[`change_${period}_pct`];
                    const fill = divergingColor(v, domain, pal);
                    return (
                      <button
                        key={m.symbol}
                        className="rounded p-2 text-left transition-[filter] hover:brightness-95 focus-visible:ring-2"
                        style={{ background: fill, color: inkOn(fill) }}
                        title={`${m.name}: ${fmtPct(v)}`}
                        onClick={() => navigate(`/stocks/${encodeURIComponent(m.symbol)}`)}
                      >
                        <div className="text-sm font-semibold">{m.symbol}</div>
                        <div className="font-mono text-xs">{fmtPct(v)}</div>
                      </button>
                    );
                  })}
                </div>
              </CardContent>
            </Card>
            {run.report && <ReportView report={run.report} />}
            {run.error && <p className="text-loss text-sm">{run.error}</p>}
          </div>
          <AgentTrace trace={run.trace} className="h-fit" />
        </div>
      )}
    </div>
  );
}
