import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";

import { EmptyState } from "@/components/charts";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { api } from "@/lib/api";
import type { CalendarEvent } from "@/lib/types";

const WINDOWS = [7, 30, 60];

function todayIst(): string {
  return new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
}

export default function ResultsCalendar() {
  const [ahead, setAhead] = useState(30);
  const q = useQuery({
    queryKey: ["calendar", ahead],
    queryFn: () => api.resultsCalendar(ahead, 14),
  });
  const today = todayIst();

  const byDate = new Map<string, CalendarEvent[]>();
  for (const e of q.data?.events ?? []) {
    byDate.set(e.event_date, [...(byDate.get(e.event_date) ?? []), e]);
  }
  const dates = [...byDate.keys()].sort();

  return (
    <div className="mx-auto flex max-w-5xl flex-col gap-4">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Results Calendar</h1>
        <p className="text-muted-foreground text-sm">
          Quarterly results and ex-dividend dates for NIFTY 50 companies (last 14 days and
          upcoming).
        </p>
      </div>
      <div className="flex gap-2">
        {WINDOWS.map((w) => (
          <Button
            key={w}
            size="sm"
            variant={ahead === w ? "secondary" : "ghost"}
            onClick={() => setAhead(w)}
          >
            Next {w} days
          </Button>
        ))}
      </div>

      {q.isPending && <div className="bg-muted h-48 animate-pulse rounded-md" />}
      {q.isError && <EmptyState title="Calendar unavailable">{q.error.message}</EmptyState>}
      {q.data && dates.length === 0 && (
        <EmptyState title="No events in this window">{q.data.note}</EmptyState>
      )}

      {dates.map((d) => (
        <Card key={d} className="gap-2 py-4">
          <CardHeader className="px-4">
            <CardTitle className="flex items-center gap-2 text-sm">
              {new Date(`${d}T00:00:00+05:30`).toLocaleDateString("en-IN", {
                weekday: "short",
                day: "numeric",
                month: "short",
                year: "numeric",
                timeZone: "Asia/Kolkata",
              })}
              {d === today && <Badge>today</Badge>}
              {d < today && <Badge variant="outline">past</Badge>}
            </CardTitle>
          </CardHeader>
          <CardContent className="px-4">
            <ul className="divide-y text-sm">
              {byDate.get(d)!.map((e) => (
                <li
                  key={`${e.symbol}-${e.event}`}
                  className="flex flex-wrap items-center gap-3 py-2"
                >
                  <Link
                    className="w-28 font-medium hover:underline"
                    to={`/stocks/${encodeURIComponent(e.symbol)}`}
                  >
                    {e.symbol}
                  </Link>
                  <Badge variant={e.event === "results" ? "secondary" : "outline"}>
                    {e.event === "results" ? "Quarterly results" : "Ex-dividend"}
                  </Badge>
                  {e.event === "results" &&
                    (e.eps_estimate_avg != null || e.revenue_estimate_avg_cr != null) && (
                      <span className="text-muted-foreground text-xs">
                        Consensus: EPS ₹{e.eps_estimate_avg ?? "—"} · revenue ₹
                        {e.revenue_estimate_avg_cr?.toLocaleString("en-IN") ?? "—"} cr
                      </span>
                    )}
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      ))}
    </div>
  );
}
