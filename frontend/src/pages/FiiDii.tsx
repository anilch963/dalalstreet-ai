import { useQuery } from "@tanstack/react-query";
import { Table2 } from "lucide-react";
import { useMemo, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { EmptyState, StatTile } from "@/components/charts";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useThemeKey } from "@/hooks/useThemeKey";
import { api } from "@/lib/api";
import { cssVar, fmtCr } from "@/lib/chart";

const RANGES = [10, 30, 60];

/** Bar with the rounded end at the data end (away from zero), square at the baseline. */
function SignedBar(props: {
  x?: number;
  y?: number;
  width?: number;
  height?: number;
  fill?: string;
  value?: number;
}) {
  const { x = 0, y = 0, width = 0, height = 0, fill, value = 0 } = props;
  const h = Math.abs(height);
  const top = height < 0 ? y + height : y;
  const r = Math.min(4, width / 2, h);
  if (h < 1) return null;
  const path =
    value >= 0
      ? `M${x},${top + h} V${top + r} Q${x},${top} ${x + r},${top} H${x + width - r} Q${x + width},${top} ${x + width},${top + r} V${top + h} Z`
      : `M${x},${top} V${top + h - r} Q${x},${top + h} ${x + r},${top + h} H${x + width - r} Q${x + width},${top + h} ${x + width},${top + h - r} V${top} Z`;
  return <path d={path} fill={fill} />;
}

function ChartTooltip({
  active,
  payload,
  label,
}: {
  active?: boolean;
  payload?: { name?: string; value?: number; color?: string }[];
  label?: string;
}) {
  if (!active || !payload?.length) return null;
  return (
    <div className="bg-card rounded-md border px-3 py-2 text-xs shadow-md">
      <div className="text-muted-foreground mb-1">{label}</div>
      {payload.map((p) => (
        <div key={p.name} className="flex items-center gap-2">
          <span className="inline-block h-0.5 w-3" style={{ background: p.color }} />
          <span className="font-mono font-semibold tabular-nums">{fmtCr(p.value)}</span>
          <span className="text-muted-foreground">{p.name}</span>
        </div>
      ))}
    </div>
  );
}

export default function FiiDii() {
  const themeKey = useThemeKey();
  const [days, setDays] = useState(30);
  const [showTable, setShowTable] = useState(false);
  const q = useQuery({ queryKey: ["flows", days], queryFn: () => api.flows(days) });

  const colors = useMemo(() => {
    void themeKey;
    return {
      fii: cssVar("--series-1"),
      dii: cssVar("--series-2"),
      grid: cssVar("--chart-grid"),
      text: cssVar("--muted-foreground"),
    };
  }, [themeKey]);

  const rows = useMemo(
    () =>
      [...(q.data?.daily?.rows ?? [])].reverse().map((r) => ({
        date: r.trade_date.slice(5),
        full: r.trade_date,
        FII: r.fii_net ?? 0,
        DII: r.dii_net ?? 0,
      })),
    [q.data],
  );
  const cumulative = (q.data?.trend?.cumulative ?? []).map((c) => ({
    date: c.trade_date.slice(5),
    FII: c.fii_cumulative,
    DII: c.dii_cumulative,
  }));
  const t = q.data?.trend;
  const axis = { stroke: colors.text, fontSize: 11, tickLine: false, axisLine: false } as const;
  const yFmt = (v: number) => `${(v / 1000).toFixed(0)}k`;

  return (
    <div className="mx-auto flex max-w-7xl flex-col gap-4">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">FII / DII Flows</h1>
        <p className="text-muted-foreground text-sm">
          NSE cash-market activity, ₹ crore. Positive = net buying.
        </p>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        {RANGES.map((d) => (
          <Button
            key={d}
            size="sm"
            variant={days === d ? "secondary" : "ghost"}
            onClick={() => setDays(d)}
          >
            {d} days
          </Button>
        ))}
        <Button
          className="ml-auto"
          size="sm"
          variant="ghost"
          onClick={() => setShowTable((v) => !v)}
        >
          <Table2 /> {showTable ? "Hide" : "Table"}
        </Button>
      </div>

      {q.isPending && <div className="bg-muted h-64 animate-pulse rounded-md" />}
      {q.isError && <EmptyState title="Flows unavailable">{q.error.message}</EmptyState>}
      {q.data && !q.data.daily?.days_available && (
        <EmptyState title="No FII/DII data yet">
          The 18:30 IST worker job fills this from NSE&apos;s daily report. If NSE refuses automated
          requests, load an export with{" "}
          <code>python -m app.scripts.ingest fii-dii --csv file.csv</code>.
        </EmptyState>
      )}

      {t && t.days_available > 0 && (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <StatTile
              label="FII net, last 5 days"
              value={fmtCr(t.fii_net_5d)}
              sub={`streak: ${t.fii_streak.direction} ${t.fii_streak.days}d`}
            />
            <StatTile
              label="DII net, last 5 days"
              value={fmtCr(t.dii_net_5d)}
              sub={`streak: ${t.dii_streak.direction} ${t.dii_streak.days}d`}
            />
            <StatTile label={`FII net, ${t.days_available} days`} value={fmtCr(t.fii_net_total)} />
            <StatTile label={`DII net, ${t.days_available} days`} value={fmtCr(t.dii_net_total)} />
          </div>

          <Card className="gap-2">
            <CardHeader>
              <CardTitle className="text-sm">Daily net flows</CardTitle>
              <CardDescription>
                {t.start_date} → {t.end_date}
              </CardDescription>
            </CardHeader>
            <CardContent className="h-72">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={rows} barGap={2} margin={{ left: 4, right: 8 }}>
                  <CartesianGrid vertical={false} stroke={colors.grid} />
                  <XAxis dataKey="date" {...axis} />
                  <YAxis tickFormatter={yFmt} {...axis} width={40} />
                  <ReferenceLine y={0} stroke={colors.text} />
                  <Tooltip
                    content={<ChartTooltip />}
                    cursor={{ fill: colors.grid, opacity: 0.5 }}
                  />
                  <Legend iconType="rect" iconSize={10} wrapperStyle={{ fontSize: 12 }} />
                  <Bar
                    dataKey="FII"
                    fill={colors.fii}
                    shape={<SignedBar />}
                    isAnimationActive={false}
                  />
                  <Bar
                    dataKey="DII"
                    fill={colors.dii}
                    shape={<SignedBar />}
                    isAnimationActive={false}
                  />
                </BarChart>
              </ResponsiveContainer>
            </CardContent>
          </Card>

          <Card className="gap-2">
            <CardHeader>
              <CardTitle className="text-sm">Cumulative net flows</CardTitle>
            </CardHeader>
            <CardContent className="h-64">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={cumulative} margin={{ left: 4, right: 8 }}>
                  <CartesianGrid vertical={false} stroke={colors.grid} />
                  <XAxis dataKey="date" {...axis} />
                  <YAxis tickFormatter={yFmt} {...axis} width={40} />
                  <ReferenceLine y={0} stroke={colors.text} />
                  <Tooltip
                    content={<ChartTooltip />}
                    cursor={{ stroke: colors.text, strokeWidth: 1 }}
                  />
                  <Legend iconType="plainline" wrapperStyle={{ fontSize: 12 }} />
                  <Line
                    dataKey="FII"
                    stroke={colors.fii}
                    strokeWidth={2}
                    dot={false}
                    isAnimationActive={false}
                  />
                  <Line
                    dataKey="DII"
                    stroke={colors.dii}
                    strokeWidth={2}
                    dot={false}
                    isAnimationActive={false}
                  />
                </LineChart>
              </ResponsiveContainer>
            </CardContent>
          </Card>

          {showTable && (
            <Card>
              <CardContent className="overflow-x-auto">
                <table className="w-full text-right text-sm">
                  <thead className="text-muted-foreground text-xs">
                    <tr>
                      <th className="py-1.5 text-left">Date</th>
                      <th>FII buy</th>
                      <th>FII sell</th>
                      <th>FII net</th>
                      <th>DII buy</th>
                      <th>DII sell</th>
                      <th>DII net</th>
                    </tr>
                  </thead>
                  <tbody className="font-mono tabular-nums">
                    {(q.data?.daily?.rows ?? []).map((r) => (
                      <tr key={r.trade_date} className="border-t">
                        <td className="py-1.5 text-left font-sans">{r.trade_date}</td>
                        <td>{r.fii_buy?.toLocaleString("en-IN") ?? "—"}</td>
                        <td>{r.fii_sell?.toLocaleString("en-IN") ?? "—"}</td>
                        <td>{fmtCr(r.fii_net)}</td>
                        <td>{r.dii_buy?.toLocaleString("en-IN") ?? "—"}</td>
                        <td>{r.dii_sell?.toLocaleString("en-IN") ?? "—"}</td>
                        <td>{fmtCr(r.dii_net)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </CardContent>
            </Card>
          )}
        </>
      )}
    </div>
  );
}
