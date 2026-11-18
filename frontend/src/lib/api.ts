/** Typed API client. Response types mirror backend Pydantic models. */
import type {
  CalendarResult,
  FlowsResponse,
  MarketOverview,
  OhlcvSeries,
  Quote,
  SectorPerformance,
  SymbolMatch,
} from "@/lib/types";

export const API_BASE_URL: string =
  import.meta.env.VITE_API_BASE_URL?.replace(/\/$/, "") ?? "http://localhost:8000";

const TOKEN_KEY = "dalalstreet.token";

export function getToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setToken(token: string | null): void {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else localStorage.removeItem(TOKEN_KEY);
  } catch {
    /* storage unavailable: session-only auth */
  }
}

export function authHeaders(): Record<string, string> {
  const t = getToken();
  return t ? { Authorization: `Bearer ${t}` } : {};
}

export type CheckStatus = "ok" | "down";

export interface HealthResponse {
  status: "ok" | "degraded";
  app: string;
  version: string;
  environment: string;
  time_ist: string;
  market_open: boolean;
  checks: Record<string, CheckStatus>;
}

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...authHeaders(), ...init?.headers },
  });
  if (!resp.ok) {
    let detail = "";
    try {
      const body = await resp.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail ?? "");
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(
      resp.status,
      detail || `${init?.method ?? "GET"} ${path} failed: ${resp.status}`,
    );
  }
  if (resp.status === 204) return undefined as T;
  return (await resp.json()) as T;
}

const enc = encodeURIComponent;

export const api = {
  health: () => request<HealthResponse>("/health"),
  ohlcv: (symbol: string, days = 365) =>
    request<OhlcvSeries>(`/api/v1/stocks/${enc(symbol)}/ohlcv?days=${days}`),
  quote: (symbol: string) => request<Quote>(`/api/v1/stocks/${enc(symbol)}/quote`),
  searchSymbols: (q: string) => request<SymbolMatch[]>(`/api/v1/symbols/search?q=${enc(q)}`),
  marketOverview: () => request<MarketOverview>("/api/v1/market/overview"),
  flows: (days = 30) => request<FlowsResponse>(`/api/v1/flows/fii-dii?days=${days}`),
  resultsCalendar: (daysAhead = 30, daysBack = 7) =>
    request<CalendarResult>(
      `/api/v1/results/calendar?days_ahead=${daysAhead}&days_back=${daysBack}`,
    ),
  sectorHeatmap: () => request<SectorPerformance>("/api/v1/sectors/heatmap"),
  watchlist: () => request<WatchlistOut>("/api/v1/watchlist"),
  addToWatchlist: (symbol: string) =>
    request<WatchlistOut>("/api/v1/watchlist/items", {
      method: "POST",
      body: JSON.stringify({ symbol }),
    }),
  removeFromWatchlist: (symbol: string) =>
    request<WatchlistOut>(`/api/v1/watchlist/items/${enc(symbol)}`, { method: "DELETE" }),
  alerts: () => request<AlertRecord[]>("/api/v1/alerts"),
  createAlert: (text: string) =>
    request<AlertSetupResult>("/api/v1/alerts", { method: "POST", body: JSON.stringify({ text }) }),
  deleteAlert: (id: number) =>
    request<{ deleted: boolean }>(`/api/v1/alerts/${id}`, { method: "DELETE" }),
};

export interface Digest {
  symbol: string;
  date: string;
  headline: string;
  bullets: string[];
  tone: string;
  price: number | null;
  change_pct: number | null;
  rsi14: number | null;
  trend: string | null;
  news: { title: string; url: string; source: string }[];
  generated_at: string;
}

export interface WatchlistOut {
  items: { symbol: string; digest: Digest | null }[];
  note: string;
}

export interface AlertRecord {
  id: number;
  rule: {
    condition: Record<string, unknown> & { type: string; symbol?: string };
    description: string;
  };
  is_active: boolean;
  created_at: string | null;
  last_triggered_at: string | null;
}

export interface AlertSetupResult {
  status: "created" | "needs_login" | "needs_clarification";
  alert_id: number | null;
  summary: string;
  errors: string[];
}
