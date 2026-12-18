import type { components } from "./api/schema";

/** The only place a figure becomes text. Nothing here computes a financial figure. */

export type Unit = components["schemas"]["MetricValue"]["unit"];

/** A figure the API does not have. Never shown as 0. */
export const DASH = "—";

const plain = (value: number, digits: number) =>
  value
    .toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits })
    .replace("-", "−");

function usd(value: number): string {
  const size = Math.abs(value);
  const sign = value < 0 ? "−" : "";
  if (size >= 1e12) return `${sign}$${plain(size / 1e12, 2)}T`;
  if (size >= 1e9) return `${sign}$${plain(size / 1e9, 2)}B`;
  if (size >= 1e6) return `${sign}$${plain(size / 1e6, 1)}M`;
  return `${sign}$${plain(size, 2)}`;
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

/** A figure in the unit the API names for it; a dash while either is missing. */
export const figure = (value: number | null | undefined, unit: Unit | undefined) =>
  value == null || unit === undefined ? DASH : BY_UNIT[unit](value);

export const count = (value: number) => value.toLocaleString("en-US");

export const when = (value: string | null | undefined) =>
  value ? new Date(value).toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" }) : DASH;
