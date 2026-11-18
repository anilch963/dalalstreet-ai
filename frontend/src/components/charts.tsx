import { ArrowDownRight, ArrowUpRight, Minus } from "lucide-react";
import type { ReactNode } from "react";

import { Card, CardContent } from "@/components/ui/card";
import { fmtPct } from "@/lib/chart";
import { cn } from "@/lib/utils";

/** Signed change with an arrow glyph: direction never relies on color alone. */
export function Change({
  value,
  className,
}: {
  value: number | null | undefined;
  className?: string;
}) {
  if (value == null) return <span className={cn("text-muted-foreground", className)}>—</span>;
  const Icon = value > 0 ? ArrowUpRight : value < 0 ? ArrowDownRight : Minus;
  return (
    <span className={cn("inline-flex items-center gap-0.5 font-mono tabular-nums", className)}>
      <Icon
        className={cn(
          "size-3.5",
          value > 0 ? "text-gain" : value < 0 ? "text-loss" : "text-muted-foreground",
        )}
        aria-hidden
      />
      {fmtPct(value)}
    </span>
  );
}

export function StatTile({
  label,
  value,
  sub,
  className,
}: {
  label: string;
  value: ReactNode;
  sub?: ReactNode;
  className?: string;
}) {
  return (
    <Card className={cn("gap-1 py-4", className)}>
      <CardContent className="px-4">
        <div className="text-muted-foreground text-xs">{label}</div>
        <div className="mt-1 font-mono text-xl tabular-nums">{value}</div>
        {sub && <div className="mt-0.5 text-xs">{sub}</div>}
      </CardContent>
    </Card>
  );
}

/** Advances / unchanged / declines as one segmented bar, direct-labelled. */
export function BreadthBar({
  advances,
  unchanged,
  declines,
}: {
  advances: number;
  unchanged: number;
  declines: number;
}) {
  const total = advances + unchanged + declines || 1;
  const seg = [
    { label: "Advances", n: advances, color: "var(--div-pos)" },
    { label: "Unchanged", n: unchanged, color: "var(--div-mid)" },
    { label: "Declines", n: declines, color: "var(--div-neg)" },
  ].filter((s) => s.n > 0);
  return (
    <div>
      <div
        className="flex h-3 w-full gap-[2px] overflow-hidden rounded"
        role="img"
        aria-label={`${advances} advances, ${unchanged} unchanged, ${declines} declines`}
      >
        {seg.map((s) => (
          <div
            key={s.label}
            title={`${s.label}: ${s.n}`}
            style={{ width: `${(s.n / total) * 100}%`, background: s.color }}
          />
        ))}
      </div>
      <div className="text-muted-foreground mt-1.5 flex justify-between text-xs">
        <span>
          <span className="text-foreground font-medium">{advances}</span> advances
        </span>
        {unchanged > 0 && <span>{unchanged} unchanged</span>}
        <span>
          <span className="text-foreground font-medium">{declines}</span> declines
        </span>
      </div>
    </div>
  );
}

/** Legend for the diverging % scale. */
export function DivergingLegend({ domain }: { domain: number }) {
  return (
    <div className="flex items-center gap-2 text-xs" aria-hidden>
      <span className="text-muted-foreground font-mono">−{domain}%</span>
      <div
        className="h-2 w-40 rounded"
        style={{
          background: "linear-gradient(90deg, var(--div-neg), var(--div-mid), var(--div-pos))",
        }}
      />
      <span className="text-muted-foreground font-mono">+{domain}%</span>
    </div>
  );
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="text-muted-foreground rounded-md border border-dashed p-6 text-center text-sm">
      <p className="text-foreground font-medium">{title}</p>
      {children && <div className="mt-1">{children}</div>}
    </div>
  );
}
