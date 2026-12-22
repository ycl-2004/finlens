import { useState } from "react";

import { NewReport } from "../reports/NewReport";
import { RunHistory } from "../reports/RunHistory";

/** Reports that cover this company, and the way to start one. */
export function ReportsTab({ ticker }: { ticker: string }) {
  const [page, setPage] = useState(1);
  return (
    <div className="grid grid-cols-1 gap-3.5">
      <NewReport tickers={ticker} />
      <RunHistory filter={{ ticker }} page={page} onPage={setPage} />
    </div>
  );
}
