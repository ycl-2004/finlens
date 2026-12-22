import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useCallback, useMemo } from "react";
import { useSearchParams } from "react-router";

import { answer, api, ApiError } from "../api/client";
import { useListAddress } from "../components/listAddress";
import { ApiUnreachable, Notice } from "../components/Notice";
import { Pager } from "../components/Pager";
import { count } from "../format";
import { CompanyTable } from "./screener/CompanyTable";
import { Filters } from "./screener/Filters";
import { IndexGuide } from "./screener/IndexGuide";
import {
  activeMetricColumns,
  isPresetActive,
  mergeFilters,
  nextSort,
  PAGE_SIZE,
  readView,
  SCREEN_METRIC_UNITS,
  serializeFilters,
  sortOf,
  thinBasePreset,
  type View,
  writeView,
} from "./screener/view";

type Narrowing = {
  q?: string;
  coverage?: View["coverage"];
  sector?: string[];
  industry?: string[];
  ttm_available?: boolean;
  filter?: string[];
};

/** How many companies each choice of a control would leave, given the other controls. */
function useCounts(narrowing: Narrowing, enabled: boolean) {
  return useQuery({
    queryKey: ["companies", "search", "counts", narrowing],
    queryFn: () => answer(api.GET("/api/companies/categories", { params: { query: narrowing } })),
    placeholderData: keepPreviousData,
    enabled,
  });
}

/** Every listed company in the index: search, narrow by coverage, sector, industry, TTM and 16 metrics, sort by any figure. */
export function ScreenerPage() {
  useListAddress();
  const [params, setParams] = useSearchParams();
  const view = useMemo(() => readView(params), [params]);
  const change = useCallback(
    (patch: Partial<View>, typing = false) =>
      setParams((now) => writeView({ ...readView(now), page: 1, ...patch }), { replace: typing }),
    [setParams],
  );

  const q = view.q || undefined;
  const coverage = view.coverage.length ? view.coverage : undefined;
  const sector = view.sector ? [view.sector] : undefined;
  const industry = view.industry ? [view.industry] : undefined;
  const ttm_available = view.ttmOnly ? true : undefined;
  const filter = view.filters.length ? serializeFilters(view.filters) : undefined;
  const sort = sortOf(view);
  const columns = useMemo(() => activeMetricColumns(view, sort), [view, sort]);

  const found = useQuery({
    queryKey: ["companies", "search", "page", { q, coverage, sector, industry, ttm_available, filter }, sort, view.page],
    queryFn: () =>
      answer(
        api.GET("/api/companies", {
          params: {
            query: {
              q,
              coverage,
              sector,
              industry,
              ttm_available,
              filter,
              sort_by: sort.by,
              order: sort.order,
              limit: PAGE_SIZE,
              offset: (view.page - 1) * PAGE_SIZE,
            },
          },
        }),
      ),
    placeholderData: keepPreviousData,
  });

  const indexMissing = found.isError && found.error instanceof ApiError && found.error.status === 503;
  const countEnabled = !indexMissing;
  const byCoverage = useCounts({ q, sector, industry, ttm_available, filter }, countEnabled);
  const bySector = useCounts({ q, coverage, ttm_available, filter }, countEnabled);
  const byIndustry = useCounts({ q, coverage, sector, ttm_available, filter }, countEnabled);

  if (found.isError) {
    if (!(found.error instanceof ApiError)) return <ApiUnreachable />;
    if (found.error.status === 503) return <IndexGuide reason={found.error.message} />;
    return <Notice>{found.error.message}</Notice>;
  }

  const page = found.data;
  const units = byCoverage.data?.metric_units ?? SCREEN_METRIC_UNITS;

  const preset = sort.order === "desc" ? thinBasePreset(sort.by) : null;
  const showOutlierHint = Boolean(preset && !isPresetActive(view.filters, preset));

  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-3">
      <Filters
        view={view}
        change={change}
        coverage={byCoverage.data?.coverage}
        sectors={bySector.data?.sectors}
        industries={byIndustry.data?.industries}
        metricCounts={byCoverage.data?.metric_counts}
      />

      {byCoverage.isError ? (
        <Notice>Category counts could not be refreshed right now; company results below are still shown.</Notice>
      ) : null}

      <section className="rounded-lg border border-line bg-surface">
        <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-2.5">
          <p aria-live="polite">
            {page ? (
              <>
                <span className="font-semibold">{count(page.total)}</span> {page.total === 1 ? "company" : "companies"}
                <span className="ml-3 text-muted">Prices as of {page.as_of_date}</span>
              </>
            ) : (
              <span className="text-muted">Loading companies…</span>
            )}
          </p>
          {page ? (
            <Pager
              label="Pages"
              page={view.page}
              size={PAGE_SIZE}
              shown={page.items.length}
              total={page.total}
              onPage={(next) => change({ page: next })}
            />
          ) : null}
        </div>

        {showOutlierHint && preset ? (
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-hairline bg-hover px-4 py-1.5 text-[12px] text-muted">
            <span>Ratios over a near-zero base sort to the top as computed.</span>
            <button
              type="button"
              onClick={() => change({ filters: mergeFilters(view.filters, preset) })}
              className="font-medium text-accent outline-none hover:underline focus-visible:underline"
            >
              Exclude thin-base outliers
            </button>
          </div>
        ) : null}

        {page ? (
          <div className={found.isPlaceholderData ? "opacity-60 transition-opacity" : "transition-opacity"}>
            <div className="overflow-x-auto">
              <CompanyTable
                companies={page.items}
                columns={columns}
                units={units}
                sort={sort}
                onSort={(by, numeric) => change({ sort: nextSort(view, by, numeric) })}
              />
            </div>
            {page.items.length === 0 ? (
              <div className="px-4 py-6 text-center text-muted">
                {page.total > 0 ? (
                  <p>
                    No companies on this page.{" "}
                    <button
                      type="button"
                      onClick={() => change({ page: 1 })}
                      className="text-accent hover:underline"
                    >
                      Back to page 1
                    </button>
                  </p>
                ) : (
                  <p>No company matches these choices.</p>
                )}
              </div>
            ) : null}
          </div>
        ) : null}
      </section>
    </div>
  );
}
