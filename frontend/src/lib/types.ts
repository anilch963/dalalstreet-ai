/** Types mirroring backend Pydantic models (app/schemas/*). */

export interface Metric {
  name: string;
  value: number | string | null;
  unit?: string | null;
  symbol?: string | null;
  source: string;
  as_of?: string | null;
}

export interface Citation {
  source: string;
  title?: string | null;
  url?: string | null;
  page?: number | null;
  doc_id?: number | null;
  agent?: string | null;
}

export interface ReportSection {
  agent: string;
  title: string;
  summary: string;
}

export interface DataGap {
  agent: string;
  status: string;
  reason?: string | null;
}

export interface Report {
  title: string;
  query: string;
  intent: string;
  subject: { symbols?: string[]; sector?: string | null; index?: string | null };
  generated_at: string;
  markdown: string;
  sections: ReportSection[];
  key_metrics: Metric[];
  data_gaps: DataGap[];
  citations: Citation[];
  notes: string[];
  revision: number;
  disclaimer: string;
  risk?: Record<string, unknown> | null;
  guardrail?: Record<string, unknown> | null;
  usage?: Record<string, unknown> | null;
}

export interface Bar {
  date: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume?: number | null;
}

export interface OhlcvSeries {
  symbol: string;
  interval: string;
  bars: Bar[];
  source: string;
}

export interface Quote {
  symbol: string;
  price: number;
  previous_close?: number | null;
  change?: number | null;
  change_pct?: number | null;
  trade_date?: string | null;
  as_of: string;
}

export interface SymbolMatch {
  symbol: string;
  name: string;
  sector?: string | null;
  score: number;
}

export type AgentStatus = "pending" | "running" | "ok" | "failed" | "skipped" | "revise";

export interface AgentTraceItem {
  agent: string;
  status: AgentStatus;
  durationMs?: number | null;
}
