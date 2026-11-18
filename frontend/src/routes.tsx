import {
  BarChart3,
  CalendarDays,
  CandlestickChart,
  Grid3x3,
  LayoutDashboard,
  MessageSquareText,
  Star,
  type LucideIcon,
} from "lucide-react";
import { lazy, type ComponentType, type LazyExoticComponent } from "react";

// Pages are code-split: each loads on first visit (charts libs stay out of the main chunk).
const MarketOverview = lazy(() => import("@/pages/MarketOverview"));
const StockDetail = lazy(() => import("@/pages/StockDetail"));
const AiChat = lazy(() => import("@/pages/AiChat"));
const SectorHeatmap = lazy(() => import("@/pages/SectorHeatmap"));
const FiiDii = lazy(() => import("@/pages/FiiDii"));
const ResultsCalendar = lazy(() => import("@/pages/ResultsCalendar"));
const Watchlist = lazy(() => import("@/pages/Watchlist"));
export const Login = lazy(() => import("@/pages/Login"));

export interface AppRoute {
  path: string;
  /** Path used for the sidebar link (differs when `path` has params). */
  navPath: string;
  label: string;
  icon: LucideIcon;
  element: LazyExoticComponent<ComponentType>;
}

export const appRoutes: AppRoute[] = [
  {
    path: "/",
    navPath: "/",
    label: "Market Overview",
    icon: LayoutDashboard,
    element: MarketOverview,
  },
  {
    path: "/stocks/:symbol?",
    navPath: "/stocks",
    label: "Stock Detail",
    icon: CandlestickChart,
    element: StockDetail,
  },
  { path: "/chat", navPath: "/chat", label: "AI Chat", icon: MessageSquareText, element: AiChat },
  {
    path: "/sectors",
    navPath: "/sectors",
    label: "Sector Heatmap",
    icon: Grid3x3,
    element: SectorHeatmap,
  },
  { path: "/flows", navPath: "/flows", label: "FII / DII", icon: BarChart3, element: FiiDii },
  {
    path: "/results",
    navPath: "/results",
    label: "Results Calendar",
    icon: CalendarDays,
    element: ResultsCalendar,
  },
  { path: "/watchlist", navPath: "/watchlist", label: "Watchlist", icon: Star, element: Watchlist },
];
