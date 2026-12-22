import type { components } from "../../api/schema";
import { DASH, figure, pct } from "../../format";
import { Term } from "../../glossary/Term";
import type { TermKey } from "../../glossary/terms";
import { type Case, CASES, type Draft, type Rate, rateProblem, RATES, yearsProblem } from "./assumptions";

type Results = components["schemas"]["DCFScenarioResults"];
type Result = components["schemas"]["DCFResult"];

const CASE_LABEL: Record<Case, string> = { bear: "Bear", base: "Base", bull: "Bull" };
const RATE_LABEL: Record<Rate, string> = {
  fcf_growth_rate: "FCF growth, a year",
  wacc: "WACC",
  terminal_growth_rate: "Terminal growth",
};
const OUTCOMES: readonly (readonly [TermKey, string, (result: Result) => string, strong?: boolean])[] = [
  ["value_per_share", "Value per share", (r) => figure(r.implied_share_price, "USD"), true],
  ["value_vs_price", "Value vs price", (r) => pct(r.upside_pct)],
  ["dcf_enterprise_value", "Enterprise value", (r) => figure(r.enterprise_value, "USD")],
  ["pv_terminal_value", "of which after the last year", (r) => figure(r.pv_terminal_value, "USD")],
];

const FIELD =
  "h-7 w-[72px] rounded-md border bg-surface px-2 text-right tabular-nums outline-none focus-visible:border-accent";
const CELL = "border-b border-hairline py-1.5 pl-2 text-right tabular-nums whitespace-nowrap";
const HEAD = "border-b border-hairline py-1.5 pr-2 text-left font-normal whitespace-nowrap";

type FieldProps = {
  label: string;
  value: string;
  /** The value the page opened with: a changed field stands out. */
  preset: string;
  problem: string | null;
  onValue: (value: string) => void;
  unit?: string;
};

function Field({ label, value, preset, problem, onValue, unit }: FieldProps) {
  const look = problem
    ? "border-caution bg-caution-surface"
    : value === preset
      ? "border-line"
      : "border-accent font-semibold text-accent";
  return (
    <span className="inline-flex items-center gap-1">
      <input
        aria-label={label}
        aria-invalid={problem !== null}
        title={problem ?? (value === preset ? undefined : `Default ${preset}${unit ?? ""}`)}
        inputMode="decimal"
        autoComplete="off"
        maxLength={10}
        value={value}
        onChange={(event) => onValue(event.target.value)}
        className={`${FIELD} ${look}`}
      />
      <span className="w-3 text-left text-faint">{unit}</span>
    </span>
  );
}

type Props = {
  fields: Draft;
  /** The fields as the page opened them. */
  defaults: Draft;
  onFields: (fields: Draft | null) => void;
  results: Results | undefined;
  /** The results belong to assumptions that have changed since. */
  stale: boolean;
};

/** Three sets of assumptions side by side, each a column of fields over the values they give. */
export function ScenarioCard({ fields, defaults, onFields, results, stale }: Props) {
  const setRate = (name: Case, rate: Rate, value: string) =>
    onFields({ ...fields, [name]: { ...fields[name], [rate]: value } });
  const yearsWrong = yearsProblem(fields.years);
  const problems = CASES.flatMap((name) =>
    RATES.flatMap((rate) => {
      const problem = rateProblem(fields[name], rate);
      return problem ? [`${CASE_LABEL[name]} ${RATE_LABEL[rate]}: ${problem}`] : [];
    }),
  );
  if (yearsWrong) problems.push(`Years projected: ${yearsWrong}`);

  return (
    <article className="min-w-0 rounded-lg border border-line bg-surface px-4 pt-3.5 pb-2.5 lg:col-span-7">
      <header className="mb-1 flex items-baseline justify-between gap-2.5">
        <h2 className="text-[13.5px] font-semibold">
          <Term k="card_scenarios" side="top">
            Scenarios
          </Term>
        </h2>
        <button
          type="button"
          disabled={fields === defaults}
          onClick={() => onFields(null)}
          className="rounded-sm text-[12px] text-accent outline-none hover:underline focus-visible:outline-2 focus-visible:outline-accent disabled:text-faint disabled:no-underline"
        >
          Reset to defaults
        </button>
      </header>
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-[12.5px]">
          <thead>
            <tr>
              <td className="border-b border-line" />
              {CASES.map((name) => (
                <th key={name} scope="col" className="border-b border-line py-1.5 pr-4 text-right font-semibold">
                  <Term k={`case_${name}`}>{CASE_LABEL[name]}</Term>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {RATES.map((rate) => (
              <tr key={rate}>
                <th scope="row" className={HEAD}>
                  <Term k={rate}>{RATE_LABEL[rate]}</Term>
                </th>
                {CASES.map((name) => (
                  <td key={name} className={CELL}>
                    <Field
                      label={`${CASE_LABEL[name]} ${RATE_LABEL[rate]}, percent`}
                      value={fields[name][rate]}
                      preset={defaults[name][rate]}
                      problem={rateProblem(fields[name], rate)}
                      onValue={(value) => setRate(name, rate, value)}
                      unit="%"
                    />
                  </td>
                ))}
              </tr>
            ))}
            <tr>
              <th scope="row" className="border-b border-line py-1.5 pr-2 text-left font-normal whitespace-nowrap">
                <Term k="projection_years">Years projected</Term>
              </th>
              <td colSpan={2} className="border-b border-line py-1.5 text-right">
                <Field
                  label="Years projected"
                  value={fields.years}
                  preset={defaults.years}
                  problem={yearsWrong}
                  onValue={(years) => onFields({ ...fields, years })}
                />
              </td>
              <td className="border-b border-line py-1.5 pr-4 text-right text-[11.5px] text-faint">all three</td>
            </tr>
          </tbody>
          <tbody aria-live="polite" aria-busy={stale} className={stale ? "opacity-50" : undefined}>
            {OUTCOMES.map(([term, label, show, strong]) => (
              <tr key={term}>
                <th scope="row" className={HEAD}>
                  <Term k={term}>{label}</Term>
                </th>
                {CASES.map((name) => (
                  <td key={name} className={`${CELL} pr-4 ${strong ? "text-[15px] font-semibold" : ""}`}>
                    {results ? show(results[name]) : DASH}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {problems.length > 0 ? (
        <ul role="alert" className="mt-2 text-[12px] text-caution">
          {problems.map((problem) => (
            <li key={problem}>{problem}</li>
          ))}
        </ul>
      ) : null}
    </article>
  );
}
