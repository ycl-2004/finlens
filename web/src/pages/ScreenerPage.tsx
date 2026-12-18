import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useCallback, useMemo } from "react";
import { useSearchParams } from "react-router";

import { answer, api, ApiError } from "../api/client";
import { ApiUnreachable, Notice } from "../components/Notice";
import { count } from "../format";
import { CompanyTable } from "./screener/CompanyTable";
import { Filters } from "./screener/Filters";
import { IndexGuide } from "./screener/IndexGuide";
import { nextSort, PAGE_SIZE, readView, sortOf, type View, writeView } from "./screener/view";

type Narrowing = { q?: string; coverage?: View["coverage"]; sector?: string[]; industry?: string[] };

/** How many companies each choice of a control would leave, given the other controls. */
function useCounts(narrowing: Narrowing) {
  return useQuery({
    queryKey: ["companies", "search", "counts", narrowing],
    queryFn: () => answer(api.GET("/api/companies/categories", { params: { query: narrowing } })),
    placeholderData: keepPreviousData,
  });
}

const PAGER = "h-7 rounded-md border border-line bg-surface px-2.5 outline-none hover:text-ink focus-visible:border-accent disabled:opacity-40";

/** Every listed company in the index: search, narrow by coverage, sector and industry, sort by any figure. */
export function ScreenerPage() {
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
  const sort = sortOf(view);

  const found = useQuery({
    queryKey: ["companies", "search", "page", { q, coverage, sector, industry }, sort, view.page],
    queryFn: () =>
      answer(
        api.GET("/api/companies", {
          params: {
            query: { q, coverage, sector, industry, sort_by: sort.by, order: sort.order, limit: PAGE_SIZE, offset: (view.page - 1) * PAGE_SIZE },
          },
        }),
      ),
    placeholderData: keepPreviousData,
  });
  const byCoverage = useCounts({ q, sector, industry });
  const bySector = useCounts({ q, coverage });
  const byIndustry = useCounts({ q, coverage, sector });

  if (found.isError) {
    if (!(found.error instanceof ApiError)) return <ApiUnreachable />;
    if (found.error.status === 503) return <IndexGuide reason={found.error.message} />;
    return <Notice>{found.error.message}</Notice>;
  }

  const page = found.data;
  const first = page && page.total ? page.offset + 1 : 0;
  const last = page ? page.offset + page.items.length : 0;
  return (
    <div className="grid gap-3">
      <Filters view={view} change={change} coverage={byCoverage.data?.coverage} sectors={bySector.data?.sectors} industries={byIndustry.data?.industries} />
      <section className="overflow-x-auto rounded-lg border border-line bg-surface">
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
          {page && page.total > PAGE_SIZE ? (
            <nav aria-label="Pages" className="flex items-center gap-2 text-muted">
              <span className="tabular-nums">
                {count(first)}–{count(last)}
              </span>
              <button type="button" className={PAGER} disabled={view.page <= 1} onClick={() => change({ page: view.page - 1 })}>
                Previous
              </button>
              <button type="button" className={PAGER} disabled={last >= page.total} onClick={() => change({ page: view.page + 1 })}>
                Next
              </button>
            </nav>
          ) : null}
        </div>
        {page ? (
          <div className={found.isPlaceholderData ? "opacity-60 transition-opacity" : "transition-opacity"}>
            <CompanyTable
              companies={page.items}
              units={byCoverage.data?.metric_units}
              sort={sort}
              onSort={(by, numeric) => change({ sort: nextSort(view, by, numeric) })}
            />
            {page.items.length === 0 ? <p className="px-4 py-6 text-center text-muted">No company matches these choices.</p> : null}
          </div>
        ) : null}
      </section>
    </div>
  );
}
