import {
  CandlestickSeries,
  ColorType,
  createChart,
  HistogramSeries,
  LineSeries,
  type IChartApi,
  type Time,
} from "lightweight-charts";
import { useEffect, useRef } from "react";

import { ema } from "@/lib/indicators";
import type { Bar } from "@/lib/types";

const EMAS = [
  { period: 20, color: "#3b82f6" },
  { period: 50, color: "#f59e0b" },
  { period: 200, color: "#a855f7" },
];

function isDark() {
  return document.documentElement.classList.contains("dark");
}

export function CandleChart({ bars, height = 380 }: { bars: Bar[]; height?: number }) {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!ref.current || bars.length === 0) return;
    const dark = isDark();
    const chart: IChartApi = createChart(ref.current, {
      height,
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: "transparent" },
        textColor: dark ? "#d4d4d4" : "#404040",
      },
      grid: {
        vertLines: { color: dark ? "#262626" : "#f0f0f0" },
        horzLines: { color: dark ? "#262626" : "#f0f0f0" },
      },
      rightPriceScale: { borderVisible: false },
      timeScale: { borderVisible: false },
      localization: { priceFormatter: (p: number) => `₹${p.toFixed(2)}` },
    });

    const candles = chart.addSeries(CandlestickSeries, {
      upColor: "#16a34a",
      downColor: "#dc2626",
      borderVisible: false,
      wickUpColor: "#16a34a",
      wickDownColor: "#dc2626",
    });
    candles.setData(
      bars.map((b) => ({
        time: b.date as Time,
        open: b.open,
        high: b.high,
        low: b.low,
        close: b.close,
      })),
    );

    const volume = chart.addSeries(HistogramSeries, {
      priceFormat: { type: "volume" },
      priceScaleId: "vol",
      color: dark ? "#404040" : "#d4d4d4",
    });
    chart.priceScale("vol").applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
    volume.setData(bars.map((b) => ({ time: b.date as Time, value: b.volume ?? 0 })));

    const closes = bars.map((b) => b.close);
    for (const { period, color } of EMAS) {
      const values = ema(closes, period);
      const line = chart.addSeries(LineSeries, {
        color,
        lineWidth: 1,
        priceLineVisible: false,
        lastValueVisible: false,
        title: `EMA${period}`,
      });
      line.setData(
        values.flatMap((v, i) => (v == null ? [] : [{ time: bars[i].date as Time, value: v }])),
      );
    }
    chart.timeScale().fitContent();
    return () => chart.remove();
  }, [bars, height]);

  return <div ref={ref} className="w-full" style={{ height }} />;
}
