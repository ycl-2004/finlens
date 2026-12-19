import type { components } from "../../api/schema";
import { DASH, figure, rateText } from "../../format";
import { Term } from "../../glossary/Term";

type Result = components["schemas"]["DCFResult"];

type Props = {
  /** The Base case. */
  result: Result | undefined;
  price: number | null;
  /** The result belongs to assumptions that have changed since. */
  stale: boolean;
  /** Shown while there is no result. */
  waiting: string;
};

const axis = (values: number[]) => [...new Set(values)].sort((a, b) => a - b);

/** Value per share of the Base case as WACC and terminal growth move, from the API's grid. */
export function SensitivityCard({ result, price, stale, waiting }: Props) {
  const cells = result?.sensitivity_grid ?? [];
  const waccs = axis(cells.map((cell) => cell.wacc));
  const growths = axis(cells.map((cell) => cell.terminal_growth_rate));
  const at = (wacc: number, growth: number) =>
    cells.find((cell) => cell.wacc === wacc && cell.terminal_growth_rate === growth)?.implied_share_price;

  return (
    <article className="min-w-0 rounded-lg border border-line bg-surface px-4 pt-3.5 pb-3 lg:col-span-5">
      <h2 className="mb-1 text-[13.5px] font-semibold">
        <Term k="card_sensitivity" side="top">
          Sensitivity of the Base case
        </Term>
      </h2>
      {result === undefined ? (
        <p className="py-8 text-center text-[12px] text-muted">{waiting}</p>
      ) : (
        <div aria-busy={stale} className={`overflow-x-auto ${stale ? "opacity-50" : ""}`}>
          <table className="w-full border-collapse text-[12.5px] tabular-nums">
            <thead>
              <tr>
                <td className="py-1.5" />
                <th scope="colgroup" colSpan={growths.length} className="py-1.5 text-right text-[12px] font-normal text-muted">
                  <Term k="terminal_growth_rate">Terminal growth</Term>
                </th>
              </tr>
              <tr>
                <th scope="col" className="border-b border-line py-1.5 pr-2 text-left text-[12px] font-normal text-muted">
                  <Term k="wacc">WACC</Term>
                </th>
                {growths.map((growth) => (
                  <th key={growth} scope="col" className="border-b border-line px-2 py-1.5 text-right font-normal text-muted">
                    {rateText(growth, 2)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {waccs.map((wacc) => (
                <tr key={wacc}>
                  <th scope="row" className="border-b border-hairline py-2 pr-2 text-left font-normal text-muted">
                    {rateText(wacc, 2)}
                  </th>
                  {growths.map((growth) => {
                    const value = at(wacc, growth);
                    const centre = wacc === result.inputs.wacc && growth === result.inputs.terminal_growth_rate;
                    const covers = value !== undefined && price !== null && value >= price;
                    return (
                      <td
                        key={growth}
                        aria-current={centre || undefined}
                        className={`border-b border-hairline px-2 py-2 text-right ${covers ? "bg-accent/10" : ""} ${
                          centre ? "font-semibold outline outline-1 -outline-offset-1 outline-axis" : ""
                        }`}
                      >
                        {value === undefined ? DASH : figure(value, "USD")}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {price !== null && cells.length > 0 ? (
        <p className="mt-2 text-[12px] text-muted">
          {cells.some((cell) => cell.implied_share_price >= price)
            ? `Tinted: at or above the price of ${figure(price, "USD")}.`
            : `Every cell is below the price of ${figure(price, "USD")}.`}
        </p>
      ) : null}
    </article>
  );
}
