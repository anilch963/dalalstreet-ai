import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bell, Loader2, Trash2 } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";

import { Change, EmptyState } from "@/components/charts";
import { SymbolSearch } from "@/components/SymbolSearch";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { api, type Digest } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtNum } from "@/lib/chart";

function DigestCard({
  symbol,
  digest,
  onRemove,
}: {
  symbol: string;
  digest: Digest | null;
  onRemove: () => void;
}) {
  return (
    <Card className="gap-3 py-4">
      <CardHeader className="flex flex-row items-start justify-between gap-2 px-4">
        <div className="min-w-0">
          <CardTitle className="text-base">
            <Link className="hover:underline" to={`/stocks/${encodeURIComponent(symbol)}`}>
              {symbol}
            </Link>
          </CardTitle>
          {digest && (
            <CardDescription className="flex flex-wrap items-center gap-2">
              <span className="font-mono">₹{fmtNum(digest.price)}</span>
              <Change value={digest.change_pct} />
              {digest.trend && <Badge variant="outline">{digest.trend}</Badge>}
            </CardDescription>
          )}
        </div>
        <Button variant="ghost" size="icon" aria-label={`Remove ${symbol}`} onClick={onRemove}>
          <Trash2 />
        </Button>
      </CardHeader>
      <CardContent className="px-4 text-sm">
        {digest ? (
          <>
            <p className="font-medium">{digest.headline}</p>
            {digest.bullets.length > 0 && (
              <ul className="text-muted-foreground mt-1 list-disc space-y-0.5 pl-5">
                {digest.bullets.map((b) => (
                  <li key={b}>{b}</li>
                ))}
              </ul>
            )}
            {digest.news.length > 0 && (
              <ul className="mt-2 space-y-0.5 text-xs">
                {digest.news.map((n) => (
                  <li key={n.url} className="truncate">
                    <a
                      className="text-blue-600 hover:underline dark:text-blue-400"
                      href={n.url}
                      target="_blank"
                      rel="noreferrer"
                    >
                      {n.title}
                    </a>
                  </li>
                ))}
              </ul>
            )}
            <p className="text-muted-foreground mt-2 text-xs">Digest for {digest.date}</p>
          </>
        ) : (
          <p className="text-muted-foreground">
            No digest yet — generated after 16:30 IST on trading days.
          </p>
        )}
      </CardContent>
    </Card>
  );
}

function Alerts() {
  const qc = useQueryClient();
  const [text, setText] = useState("");
  const alerts = useQuery({ queryKey: ["alerts"], queryFn: api.alerts });
  const create = useMutation({
    mutationFn: api.createAlert,
    onSuccess: (r) => {
      if (r.status === "created") {
        toast.success(r.summary);
        setText("");
        void qc.invalidateQueries({ queryKey: ["alerts"] });
      } else {
        toast.warning(r.summary);
      }
    },
    onError: (e) => toast.error((e as Error).message),
  });
  const remove = useMutation({
    mutationFn: api.deleteAlert,
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["alerts"] }),
    onError: (e) => toast.error((e as Error).message),
  });

  return (
    <Card className="gap-3">
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          <Bell className="size-4" /> Alerts
        </CardTitle>
        <CardDescription>
          Describe an alert in plain English — price levels, % moves, RSI, moving averages, FII
          selling or news. Alerts arrive here as notifications while the market is open.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <form
          className="flex gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (text.trim().length >= 5) create.mutate(text.trim());
          }}
        >
          <input
            className="bg-card h-10 min-w-0 flex-1 rounded-md border px-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring/50"
            placeholder="e.g. Alert me if Infosys falls 3% in a day"
            value={text}
            maxLength={500}
            onChange={(e) => setText(e.target.value)}
            aria-label="New alert"
          />
          <Button type="submit" disabled={create.isPending || text.trim().length < 5}>
            {create.isPending && <Loader2 className="animate-spin" />} Add
          </Button>
        </form>
        {alerts.isPending && <Skeleton className="h-16" />}
        {alerts.isError && (
          <p className="text-loss text-sm">Alerts unavailable: {alerts.error.message}</p>
        )}
        {alerts.data?.length === 0 && (
          <p className="text-muted-foreground text-sm">No alerts yet.</p>
        )}
        <ul className="divide-y text-sm">
          {alerts.data?.map((a) => (
            <li key={a.id} className="flex items-center gap-2 py-2">
              <span className="min-w-0 flex-1 truncate">{a.rule.description}</span>
              <Badge variant="outline">{a.rule.condition.type.replaceAll("_", " ")}</Badge>
              {a.last_triggered_at && (
                <span className="text-muted-foreground hidden text-xs sm:inline">
                  last fired{" "}
                  {new Date(a.last_triggered_at).toLocaleString("en-IN", {
                    timeZone: "Asia/Kolkata",
                  })}
                </span>
              )}
              <Button
                variant="ghost"
                size="icon"
                aria-label="Delete alert"
                onClick={() => remove.mutate(a.id)}
              >
                <Trash2 />
              </Button>
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  );
}

export default function Watchlist() {
  const { user, loading } = useAuth();
  const qc = useQueryClient();
  const wl = useQuery({ queryKey: ["watchlist"], queryFn: api.watchlist, enabled: !!user });
  const add = useMutation({
    mutationFn: api.addToWatchlist,
    onSuccess: (d) => qc.setQueryData(["watchlist"], d),
    onError: (e) => toast.error((e as Error).message),
  });
  const remove = useMutation({
    mutationFn: api.removeFromWatchlist,
    onSuccess: (d) => qc.setQueryData(["watchlist"], d),
    onError: (e) => toast.error((e as Error).message),
  });

  if (loading) return <Skeleton className="mx-auto h-40 max-w-5xl" />;
  if (!user) {
    return (
      <div className="mx-auto max-w-5xl">
        <EmptyState title="Log in to use your watchlist">
          Save stocks, get a daily AI digest after market close and set live alerts.{" "}
          <Link className="text-foreground underline" to="/login" state={{ from: "/watchlist" }}>
            Log in or sign up
          </Link>
        </EmptyState>
      </div>
    );
  }

  return (
    <div className="mx-auto flex max-w-5xl flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Watchlist</h1>
          <p className="text-muted-foreground text-sm">
            {wl.data?.note ?? "Your stocks and daily AI digests."}
          </p>
        </div>
        <SymbolSearch
          className="w-full sm:w-80"
          placeholder="Add a stock…"
          onSelect={(s) => add.mutate(s)}
        />
      </div>

      {wl.isPending && (
        <div className="grid gap-3 md:grid-cols-2">
          {[0, 1].map((i) => (
            <Skeleton key={i} className="h-40" />
          ))}
        </div>
      )}
      {wl.isError && <EmptyState title="Watchlist unavailable">{wl.error.message}</EmptyState>}
      {wl.data?.items.length === 0 && (
        <EmptyState title="Your watchlist is empty">Search for a stock above to add it.</EmptyState>
      )}
      <div className="grid gap-3 md:grid-cols-2">
        {wl.data?.items.map((i) => (
          <DigestCard
            key={i.symbol}
            symbol={i.symbol}
            digest={i.digest}
            onRemove={() => remove.mutate(i.symbol)}
          />
        ))}
      </div>

      <Alerts />
    </div>
  );
}
