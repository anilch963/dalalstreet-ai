/** Chart helpers: theme-aware palette lookup, diverging scale, formatting. */

export function cssVar(name: string): string {
  if (typeof window === "undefined") return "";
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

function hexToRgb(hex: string): [number, number, number] {
  const h = hex.replace("#", "");
  return [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16)) as [number, number, number];
}

function mix(a: string, b: string, t: number): string {
  const [ar, ag, ab] = hexToRgb(a);
  const [br, bg, bb] = hexToRgb(b);
  const c = (x: number, y: number) => Math.round(x + (y - x) * t);
  return `rgb(${c(ar, br)}, ${c(ag, bg)}, ${c(ab, bb)})`;
}

export interface DivergingPalette {
  pos: string;
  neg: string;
  mid: string;
}

export function divergingPalette(): DivergingPalette {
  return {
    pos: cssVar("--div-pos") || "#2a78d6",
    neg: cssVar("--div-neg") || "#e34948",
    mid: cssVar("--div-mid") || "#f0efec",
  };
}

/** Diverging color for a % change: neutral gray at 0, saturating at ±`domain`. */
export function divergingColor(
  value: number | null | undefined,
  domain: number,
  p: DivergingPalette,
) {
  if (value == null || Number.isNaN(value)) return p.mid;
  const t = Math.min(1, Math.abs(value) / domain);
  return mix(p.mid, value >= 0 ? p.pos : p.neg, t);
}

/** Readable text on a fill: dark ink on light fills, light ink on dark fills. */
export function inkOn(fill: string): string {
  const m = fill.match(/\d+/g);
  const [r, g, b] = m ? m.slice(0, 3).map(Number) : hexToRgb(fill);
  const lum = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255;
  return lum > 0.6 ? "#0b0b0b" : "#ffffff";
}

export const fmtPct = (v: number | null | undefined, digits = 2) =>
  v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(digits)}%`;

export const fmtNum = (v: number | null | undefined, digits = 2) =>
  v == null ? "—" : v.toLocaleString("en-IN", { maximumFractionDigits: digits });

export const fmtCr = (v: number | null | undefined) =>
  v == null ? "—" : `${v > 0 ? "+" : ""}₹${Math.round(v).toLocaleString("en-IN")} cr`;
