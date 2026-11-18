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

export interface GlobalQuote {
  key: string;
  name: string;
  price: number;
  change?: number | null;
  change_pct?: number | null;
  unit: string;
  trade_date?: string | null;
}

export interface Mover {
  symbol: string;
  close: number;
  previous_close: number;
  change_pct: number;
}

export interface Breadth {
  index: string;
  as_of: string | null;
  advances: number;
  declines: number;
  unchanged: number;
  total: number;
  advance_decline_ratio: number | null;
  top_gainers: Mover[];
  top_losers: Mover[];
  source: string;
}

export interface MemberPerformance {
  symbol: string;
  name: string;
  close: number;
  change_1d_pct: number | null;
  change_1w_pct: number | null;
  change_1m_pct: number | null;
}

export interface SectorStats {
  sector: string;
  members: MemberPerformance[];
  avg_change_1d_pct: number | null;
  avg_change_1w_pct: number | null;
  avg_change_1m_pct: number | null;
  advances_1d: number;
  declines_1d: number;
}

export interface SectorPerformance {
  index: string;
  as_of: string | null;
  index_avg_change_1d_pct: number | null;
  index_avg_change_1w_pct: number | null;
  index_avg_change_1m_pct: number | null;
  sectors: SectorStats[];
  missing: string[];
  source: string;
}

export interface FiiDiiRow {
  trade_date: string;
  fii_buy?: number | null;
  fii_sell?: number | null;
  fii_net?: number | null;
  dii_buy?: number | null;
  dii_sell?: number | null;
  dii_net?: number | null;
}

export interface FlowTrend {
  days_available: number;
  start_date: string | null;
  end_date: string | null;
  fii_net_total: number;
  dii_net_total: number;
  fii_net_5d: number;
  dii_net_5d: number;
  fii_net_20d: number;
  dii_net_20d: number;
  fii_streak: { direction: string; days: number };
  dii_streak: { direction: string; days: number };
  cumulative: { trade_date: string; fii_cumulative: number; dii_cumulative: number }[];
}

export interface FlowsResponse {
  daily: { days_available: number; rows: FiiDiiRow[]; note?: string | null } | null;
  trend: FlowTrend | null;
  errors: Record<string, string>;
}

export interface MarketOverview {
  time_ist: string;
  market_open: boolean;
  indices: Quote[];
  global: GlobalQuote[];
  breadth: Breadth | null;
  sectors: SectorStats[];
  flows: FlowTrend | null;
  errors: Record<string, string>;
}

export interface CalendarEvent {
  symbol: string;
  event: "results" | "ex_dividend";
  event_date: string;
  eps_estimate_avg?: number | null;
  revenue_estimate_avg_cr?: number | null;
}

export interface CalendarResult {
  start: string;
  end: string;
  events: CalendarEvent[];
  source: string;
  note?: string | null;
}

export type AgentStatus = "pending" | "running" | "ok" | "failed" | "skipped" | "revise";

export interface AgentTraceItem {
  agent: string;
  status: AgentStatus;
  durationMs?: number | null;
}
