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
import type { ComponentType } from "react";

import AiChat from "@/pages/AiChat";
import FiiDii from "@/pages/FiiDii";
import MarketOverview from "@/pages/MarketOverview";
import ResultsCalendar from "@/pages/ResultsCalendar";
import SectorHeatmap from "@/pages/SectorHeatmap";
import StockDetail from "@/pages/StockDetail";
import Watchlist from "@/pages/Watchlist";

export interface AppRoute {
  path: string;
  /** Path used for the sidebar link (differs when `path` has params). */
  navPath: string;
  label: string;
  icon: LucideIcon;
  element: ComponentType;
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
