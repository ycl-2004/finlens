import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";

import { answer, api, ApiError } from "../../api/client";
import type { components } from "../../api/schema";
import { Notice } from "../../components/Notice";
import { SKIP_TEXT } from "../../glossary/forecastTerms";
import { type Draft, draftOf, requestOf } from "./assumptions";
import { ReverseDcfCard } from "./ReverseDcfCard";
import { ScenarioCard } from "./ScenarioCard";
import { SensitivityCard } from "./SensitivityCard";
import { StartingFigures } from "./StartingFigures";

type Schemas = components["schemas"];

type Props = {
  ticker: string;
  snapshot: Schemas["LiveSnapshot"];
  /** The reader's own assumptions, or null for the API's defaults. */
  draft: Draft | null;
  onDraft: (draft: Draft | null) => void;
};

/** What the price assumes and what three sets of assumptions give. Local math, no LLM. */
export function ForecastTab({ ticker, snapshot, draft, onDraft }: Props) {
  const forecast = snapshot.forecasts[ticker];
  if (!forecast?.scenarios) {
    return (
      <article className="rounded-lg border border-line bg-surface px-4 py-3.5">
        <h2 className="text-[13.5px] font-semibold">No DCF for {ticker}</h2>
        <p lang={forecast?.skip ? "zh-CN" : undefined} className="mt-1.5 max-w-[72ch] text-muted">
          {forecast?.skip ? SKIP_TEXT[forecast.skip] : snapshot.errors.join(" ") || "No financial statements returned."}
        </p>
      </article>
    );
  }
  return (
    <Forecast
      ticker={ticker}
      seed={forecast.scenarios}
      notes={forecast.notes ?? []}
      metrics={snapshot.ground_truth_metrics}
      draft={draft}
      onDraft={onDraft}
    />
  );
}

/** `value` once it has stood still for a moment, so that typing does not send a request per key. */
function useSettled<T>(value: T, ms: number): T {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), ms);
    return () => clearTimeout(timer);
  }, [value, ms]);
  return settled;
}

type ForecastProps = Omit<Props, "snapshot"> & {
  seed: Schemas["DCFScenarios"];
  notes: readonly string[];
  metrics: Record<string, Schemas["MetricValue"]>;
};

function Forecast({ ticker, seed, notes, metrics, draft, onDraft }: ForecastProps) {
  const defaults = useMemo(() => draftOf(seed), [seed]);
  const fields = draft ?? defaults;
  const settled = useSettled(fields, 300);
  const body = useMemo(() => requestOf(settled, seed), [settled, seed]);
  const price = seed.base.current_price ?? null;

  // The same request always has the same answer. While a field is wrong, the last answer stays in view
  const scenarios = useQuery({
    queryKey: ["dcf", "scenarios", body],
    queryFn: ({ signal }) => answer(api.POST("/api/valuation/dcf/scenarios", { body: body!, signal })),
    enabled: body !== null,
    placeholderData: keepPreviousData,
    staleTime: Infinity,
  });
  const reverse = useQuery({
    queryKey: ["dcf", "reverse", body?.base],
    queryFn: ({ signal }) =>
      answer(
        api.POST("/api/valuation/dcf/reverse", {
          body: { ...body!.base, current_price: price!, growth_stages: undefined },
          signal,
        }),
      ),
    enabled: body !== null && price !== null,
    placeholderData: keepPreviousData,
    staleTime: Infinity,
  });

  const behind = fields !== settled || body === null;
  const failed = scenarios.error ?? reverse.error;
  // What stands in for a result that is not there
  const waiting = body === null ? "Correct the marked fields to calculate." : failed ? "Not calculated." : "Calculating…";

  return (
    <div className="grid grid-cols-1 gap-3.5 lg:grid-cols-12">
      {failed ? (
        <div className="lg:col-span-12">
          <Notice>
            {failed instanceof ApiError ? failed.message : "The API did not answer the calculation."}{" "}
            <button
              type="button"
              className="font-medium underline"
              onClick={() => {
                if (scenarios.isError) void scenarios.refetch();
                if (reverse.isError) void reverse.refetch();
              }}
            >
              Retry
            </button>
          </Notice>
        </div>
      ) : null}
      <ReverseDcfCard
        ticker={ticker}
        price={price}
        result={reverse.data}
        stale={behind || reverse.isPlaceholderData}
        waiting={waiting}
        metrics={metrics}
      />
      <ScenarioCard
        fields={fields}
        defaults={defaults}
        onFields={onDraft}
        results={scenarios.data}
        stale={behind || scenarios.isPlaceholderData}
      />
      <SensitivityCard
        result={scenarios.data?.base}
        price={price}
        stale={behind || scenarios.isPlaceholderData}
        waiting={waiting}
      />
      <StartingFigures base={seed.base} notes={notes} metrics={metrics} />
    </div>
  );
}
