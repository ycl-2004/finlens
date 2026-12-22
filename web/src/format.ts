import type { components } from "./api/schema";

/** The only place a figure becomes text. Nothing here computes a financial figure. */

export type Unit = components["schemas"]["MetricValue"]["unit"];

/** A figure the API does not have. Never shown as 0. */
export const DASH = "—";

/** Drop negative zero after rounding at `digits` so −0.001 never displays as "−0.00". */
function cleanZero(value: number, digits: number): number {
  const factor = 10 ** digits;
  const rounded = Math.round(value * factor) / factor;
  return rounded === 0 ? 0 : value;
}

const plain = (value: number, digits: number) =>
  cleanZero(value, digits)
    .toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits })
    .replace("-", "−");

function usd(value: number): string {
  const size = Math.abs(value);
  if (size >= 999.995e9) return `${value < 0 ? "−" : ""}$${plain(size / 1e12, 2)}T`;
  if (size >= 999.95e6) return `${value < 0 ? "−" : ""}$${plain(size / 1e9, 2)}B`;
  if (size >= 1e6) return `${value < 0 ? "−" : ""}$${plain(size / 1e6, 1)}M`;
  const cleaned = cleanZero(value, 2);
  return `${cleaned < 0 ? "−" : ""}$${plain(Math.abs(cleaned), 2)}`;
}

const BY_UNIT: Record<Unit, (value: number) => string> = {
  USD: usd,
  USD_M: (value) => usd(value * 1e6),
  USD_B: (value) => usd(value * 1e9),
  pct: (value) => `${plain(value, 2)}%`,
  multiple: (value) => `${plain(value, 2)}x`,
  ratio: (value) => plain(value, 2),
  shares: (value) => plain(value, 0),
  days: (value) => plain(value, 0),
};

/** A figure in the unit the API names for it; a dash while either is missing or non-finite. */
export const figure = (value: number | null | undefined, unit: Unit | undefined) =>
  value == null || !Number.isFinite(value) || unit === undefined ? DASH : BY_UNIT[unit](value);

/** Plain formatted number with unicode minus; a dash when missing or non-finite. */
export const num = (value: number | null | undefined, digits = 2) =>
  value == null || !Number.isFinite(value) ? DASH : plain(value, digits);

export const pct = (value: number | null | undefined) => figure(value, "pct");

/** A rate the API gives as a fraction (0.145), as percent text for an input field ("14.5"). */
export const percentText = (rate: number | null | undefined) =>
  rate == null ? "" : String(Number((rate * 100).toFixed(4)));

/** A rate the API gives as a fraction, shown as percent (0.2902 is "29.0%"). */
export const rateText = (rate: number | null | undefined, digits = 1) =>
  rate == null || !Number.isFinite(rate) ? DASH : `${plain(rate * 100, digits)}%`;

/** Percentage-point difference (e.g. excess return vs SPY), optionally signed. */
export function pp(value: number | null | undefined, signed = false): string {
  if (value == null || !Number.isFinite(value)) return DASH;
  const cleaned = cleanZero(value, 2);
  const prefix = signed && cleaned > 0 ? "+" : "";
  return `${prefix}${plain(cleaned, 2)} pp`;
}

/** Compact display scaling for share counts on charts (e.g. 24.51B, 794.0M). */
export function compactShares(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return DASH;
  const size = Math.abs(value);
  const sign = value < 0 ? "−" : "";
  if (size >= 999.95e6) return `${sign}${plain(size / 1e9, 2)}B`;
  if (size >= 1e6) return `${sign}${plain(size / 1e6, 1)}M`;
  if (size >= 1e3) return `${sign}${plain(size / 1e3, 1)}K`;
  return `${sign}${plain(size, 0)}`;
}

export type DollarScale = { divisor: number; suffix: string; label: string };

/** Pick one uniform display scale ($B / $M / $K / $) for a money chart from its raw USD values. */
export function dollarScale(values: readonly (number | null | undefined)[]): DollarScale {
  let peak = 0;
  for (const v of values) {
    if (v != null && Number.isFinite(v)) peak = Math.max(peak, Math.abs(v));
  }
  if (peak >= 1e9) return { divisor: 1e9, suffix: "B", label: "billions" };
  if (peak >= 1e6) return { divisor: 1e6, suffix: "M", label: "millions" };
  if (peak >= 1e3) return { divisor: 1e3, suffix: "K", label: "thousands" };
  return { divisor: 1, suffix: "", label: "USD" };
}

export const scaledUsd = (value: number | null | undefined, scale: DollarScale): string =>
  value == null || !Number.isFinite(value)
    ? DASH
    : `${cleanZero(value, 2) < 0 ? "−" : ""}$${plain(Math.abs(cleanZero(value, 2)), scale.suffix === "M" ? 1 : 2)}${scale.suffix}`;

/** What a model call costs: a fraction of a cent has to stay visible ("$0.005"). */
export const modelCost = (value: number) => `$${plain(value, 3)}`;

/** A duration the API gives in milliseconds ("16.1 s"). */
export const seconds = (ms: number) => `${plain(ms / 1000, 1)} s`;

/** Time gone by as a clock shows it ("1:05"). */
export function clock(ms: number): string {
  const total = Math.max(0, Math.floor(ms / 1000));
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
}

export const count = (value: number) => value.toLocaleString("en-US");

export function when(value: string | null | undefined): string {
  if (!value) return DASH;
  const dt = new Date(value);
  if (Number.isNaN(dt.getTime())) return DASH;
  return dt.toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" });
}

const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"] as const;

/** Format a YYYY-MM-DD trading date with its UTC weekday (e.g. "Fri 2026-11-06"). */
export function weekdayDate(iso: string): string {
  const dt = new Date(`${iso}T00:00:00Z`);
  if (Number.isNaN(dt.getTime())) return iso;
  return `${WEEKDAYS[dt.getUTCDay()]} ${iso}`;
}

/** Calendar-day gap between two ISO dates (for explaining weekend/holiday breaks on trading charts). */
export function calendarDayGap(prevIso: string | undefined, currIso: string): number {
  if (!prevIso) return 1;
  const a = Date.parse(`${prevIso}T00:00:00Z`);
  const b = Date.parse(`${currIso}T00:00:00Z`);
  if (Number.isNaN(a) || Number.isNaN(b)) return 1;
  return Math.max(0, Math.round((b - a) / 86_400_000));
}
