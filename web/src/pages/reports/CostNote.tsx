import { useQuery } from "@tanstack/react-query";

import { reportEstimate } from "../../api/queries";
import { modelCost } from "../../format";
import { Term } from "../../glossary/Term";

/** What the paid button beside it costs, and how long it takes. `again` leaves out what only a first report needs. */
export function CostNote({ again = false }: { again?: boolean }) {
  const { data } = useQuery(reportEstimate);
  return (
    <p className="text-[12px] text-muted">
      <Term k="report_cost">
        {data ? (
          <>
            Paid: about {modelCost(data.avg_cost_usd)} of DeepSeek usage, {data.typical_seconds} to {data.slow_seconds}{" "}
            seconds
            {data.is_peak_price ? " (peak hours: twice the usual price)" : ""}
          </>
        ) : (
          "Paid: calls the DeepSeek model"
        )}
      </Term>
      .{again ? null : " The first report on a company also indexes its filings: about half a minute more, a minute and a half for a large bank."}
    </p>
  );
}
