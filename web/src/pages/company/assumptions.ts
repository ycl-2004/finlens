import type { components } from "../../api/schema";
import { num, percentText } from "../../format";

type Schemas = components["schemas"];

export const CASES = ["bear", "base", "bull"] as const;
export type Case = (typeof CASES)[number];

export const RATES = ["fcf_growth_rate", "wacc", "terminal_growth_rate"] as const;
export type Rate = (typeof RATES)[number];

/** What the fields hold: text as typed, rates in percent. */
export type Draft = { years: string } & Record<Case, Record<Rate, string>>;

/** What the API accepts, in percent. A test holds these to the API contract. */
export const RATE_LIMITS: Record<Rate, { min: number; max: number; minAllowed: boolean }> = {
  fcf_growth_rate: { min: -50, max: 100, minAllowed: false },
  wacc: { min: 2, max: 35, minAllowed: false },
  terminal_growth_rate: { min: 0, max: 6, minAllowed: true },
};
export const YEAR_LIMITS = { min: 3, max: 10 };

const ratesOf = (inputs: Schemas["DCFInputs"], changes: Schemas["ScenarioOverrides"] = {}): Record<Rate, string> => ({
  fcf_growth_rate: percentText(changes.fcf_growth_rate ?? inputs.fcf_growth_rate),
  wacc: percentText(changes.wacc ?? inputs.wacc),
  terminal_growth_rate: percentText(changes.terminal_growth_rate ?? inputs.terminal_growth_rate),
});

/** The fields as the API's default cases fill them. */
export const draftOf = ({ base, bear, bull }: Schemas["DCFScenarios"]): Draft => ({
  years: String(base.projection_years),
  bear: ratesOf(base, bear),
  base: ratesOf(base),
  bull: ratesOf(base, bull),
});

const numberIn = (text: string) => (text.trim() === "" ? NaN : Number(text));

export function rateProblem(rates: Record<Rate, string>, rate: Rate): string | null {
  const { min, max, minAllowed } = RATE_LIMITS[rate];
  const value = numberIn(rates[rate]);
  if (Number.isNaN(value)) return "Enter a number.";
  if (value >= max || value < min || (value === min && !minAllowed)) {
    return `${minAllowed ? "From" : "Above"} ${num(min, 0)}% and below ${max}%.`;
  }
  if (rate === "terminal_growth_rate" && value >= numberIn(rates.wacc)) return "Must stay below WACC.";
  return null;
}

export function yearsProblem(years: string): string | null {
  const value = numberIn(years);
  return Number.isInteger(value) && value >= YEAR_LIMITS.min && value <= YEAR_LIMITS.max
    ? null
    : `A whole number from ${YEAR_LIMITS.min} to ${YEAR_LIMITS.max}.`;
}

/** The request for these fields, on the company's own starting figures. Null while a field cannot be sent. */
export function requestOf(draft: Draft, seed: Schemas["DCFScenarios"]): Schemas["DCFScenarios"] | null {
  const wrong = CASES.some((name) => RATES.some((rate) => rateProblem(draft[name], rate)));
  if (wrong || yearsProblem(draft.years)) return null;
  const rates = (name: Case) =>
    Object.fromEntries(RATES.map((rate) => [rate, fraction(draft[name][rate])])) as Record<Rate, number>;
  return {
    base: { ...seed.base, ...rates("base"), projection_years: Number(draft.years) },
    bear: rates("bear"),
    bull: rates("bull"),
  };
}

/** 14.5 as typed is 0.145 for the API, without binary dust such as 0.14500000000000002. */
const fraction = (percent: string) => Number((Number(percent) / 100).toFixed(6));
