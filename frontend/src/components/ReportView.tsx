import { AlertTriangle, ExternalLink, Info, ShieldCheck } from "lucide-react";
import { useState } from "react";

import { Markdown } from "@/components/Markdown";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import type { Citation, Metric, Report } from "@/lib/types";

function formatValue(m: Metric): string {
  if (typeof m.value !== "number") return String(m.value ?? "—");
  const v = m.value.toLocaleString("en-IN", { maximumFractionDigits: 2 });
  if (m.unit === "INR") return `₹${v}`;
  if (m.unit === "%") return `${v}%`;
  if (m.unit === "INR crore") return `₹${v} cr`;
  return m.unit ? `${v} ${m.unit}` : v;
}

export function CitationLink({ c, onOpen }: { c: Citation; onOpen?: (c: Citation) => void }) {
  const label = [c.title ?? c.source, c.page ? `p.${c.page}` : null].filter(Boolean).join(", ");
  if (onOpen && c.doc_id) {
    return (
      <button
        className="text-blue-600 hover:underline dark:text-blue-400"
        onClick={() => onOpen(c)}
      >
        {label}
      </button>
    );
  }
  if (c.url) {
    return (
      <a
        className="inline-flex items-center gap-1 text-blue-600 hover:underline dark:text-blue-400"
        href={c.url}
        target="_blank"
        rel="noreferrer"
      >
        {label} <ExternalLink className="size-3" />
      </a>
    );
  }
  return <span>{label}</span>;
}

export function ReportView({
  report,
  onOpenCitation,
}: {
  report: Report;
  onOpenCitation?: (c: Citation) => void;
}) {
  const [showMetrics, setShowMetrics] = useState(false);
  const risk = report.risk as { score?: number; level?: string } | null | undefined;
  const guard = report.guardrail as
    | { passed: boolean; numbers_checked: number; numbers_verified: number; unverified?: string[] }
    | null
    | undefined;
  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center gap-2">
          <CardTitle className="text-lg">{report.title}</CardTitle>
          <Badge variant="secondary">{report.intent.replaceAll("_", " ")}</Badge>
          {risk?.level && (
            <Badge variant={risk.level === "high" ? "destructive" : "secondary"}>
              risk: {risk.level} ({risk.score})
            </Badge>
          )}
          {guard && (
            <Badge
              variant={guard.passed ? "success" : "destructive"}
              title={
                guard.unverified?.length
                  ? `Not matched to source data: ${guard.unverified.join(", ")}`
                  : "Every figure was matched to tool data"
              }
            >
              <ShieldCheck />
              fact-checked · {guard.numbers_verified}/{guard.numbers_checked} figures verified
              {report.revision > 0 ? ` · rev ${report.revision}` : ""}
            </Badge>
          )}
        </div>
        <CardDescription>
          Generated{" "}
          {new Date(report.generated_at).toLocaleString("en-IN", { timeZone: "Asia/Kolkata" })} IST
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {report.notes.length > 0 && (
          <div className="bg-muted flex gap-2 rounded-md p-3 text-xs">
            <Info className="mt-0.5 size-4 shrink-0" />
            <ul className="space-y-1">
              {report.notes.map((n) => (
                <li key={n}>{n}</li>
              ))}
            </ul>
          </div>
        )}
        <Markdown>{report.markdown}</Markdown>

        {report.data_gaps.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5 text-xs">
            <AlertTriangle className="size-4 text-amber-500" />
            <span className="text-muted-foreground">Not included:</span>
            {report.data_gaps.map((g) => (
              <Badge key={g.agent} variant="outline" title={g.reason ?? undefined}>
                {g.agent.replaceAll("_", " ")} ({g.status})
              </Badge>
            ))}
          </div>
        )}

        {report.key_metrics.length > 0 && (
          <div>
            <Button variant="ghost" size="sm" onClick={() => setShowMetrics((v) => !v)}>
              {showMetrics ? "Hide" : "Show"} source data ({report.key_metrics.length} metrics)
            </Button>
            {showMetrics && (
              <div className="mt-2 max-h-80 overflow-auto rounded-md border">
                <table className="w-full text-left text-xs">
                  <thead className="bg-muted sticky top-0">
                    <tr>
                      <th className="px-2 py-1.5">Metric</th>
                      <th className="px-2 py-1.5">Symbol</th>
                      <th className="px-2 py-1.5 text-right">Value</th>
                      <th className="px-2 py-1.5">Source</th>
                      <th className="px-2 py-1.5">As of</th>
                    </tr>
                  </thead>
                  <tbody>
                    {report.key_metrics.map((m, i) => (
                      <tr key={`${m.name}-${m.symbol}-${i}`} className="border-t">
                        <td className="px-2 py-1">{m.name}</td>
                        <td className="px-2 py-1">{m.symbol ?? ""}</td>
                        <td className="px-2 py-1 text-right font-mono tabular-nums">
                          {formatValue(m)}
                        </td>
                        <td className="text-muted-foreground px-2 py-1">{m.source}</td>
                        <td className="text-muted-foreground px-2 py-1">{m.as_of ?? ""}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}

        {report.citations.length > 0 && (
          <div className="text-xs">
            <span className="text-muted-foreground">Sources: </span>
            {report.citations.map((c, i) => (
              <span key={`${c.source}-${c.title}-${c.page}-${i}`}>
                {i > 0 && " · "}
                <CitationLink c={c} onOpen={onOpenCitation} />
              </span>
            ))}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
