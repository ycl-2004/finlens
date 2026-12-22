import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useId, useState } from "react";
import { useNavigate } from "react-router";

import { answer, api, ApiError } from "../../api/client";
import { runStatus } from "../../api/queries";
import { PRIMARY } from "../../components/buttons";
import { Term } from "../../glossary/Term";
import { CostNote } from "./CostNote";

const MAX_COMPANIES = 4;
const FIELD = "rounded-md border border-line bg-surface px-2.5 outline-none focus-visible:border-accent";

/** The tickers typed into one field, in the order typed. */
export const tickersIn = (text: string) => [
  ...new Set(
    text
      .toUpperCase()
      .split(/[\s,;]+/)
      .filter(Boolean),
  ),
];

/** A report on a ticker nobody has filed under costs as much as any other, and says nothing. */
async function refuseUnknown(tickers: readonly string[]) {
  await Promise.all(
    tickers.map(async (ticker) => {
      try {
        await answer(api.GET("/api/companies/{ticker}", { params: { path: { ticker } } }));
      } catch (error) {
        if (error instanceof ApiError && error.status === 404) {
          throw new Error(`${ticker} is not in the company index. Nothing was started.`);
        }
        // Without an index there is nothing to check against: SEC decides when the report runs
      }
    }),
  );
}

async function start(tickers: string[], question: string) {
  await refuseUnknown(tickers);
  const query = question.trim();
  const params = { query: { background: true } };
  const [ticker = "", ...others] = tickers;
  return others.length === 0
    ? answer(api.POST("/api/analyze", { params, body: { ticker, query, mode: "single_stock", enable_verifier: true } }))
    : answer(api.POST("/api/compare", { params, body: { tickers, query, enable_verifier: true } }));
}

type Props = {
  /** What the fields start with. */
  tickers?: string;
  question?: string;
};

/** Start a report, on one company or comparing up to four. The button is the only thing that spends money. */
export function NewReport({ tickers: initialTickers = "", question: initialQuestion = "" }: Props) {
  const [text, setText] = useState(initialTickers);
  const [question, setQuestion] = useState(initialQuestion);
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const id = useId();

  const tickers = tickersIn(text);
  const run = useMutation({
    mutationFn: () => start(tickers, question),
    onSuccess: ({ run_id }) => {
      void queryClient.invalidateQueries({ queryKey: ["runs"] });
      void queryClient.prefetchQuery(runStatus(run_id));
      void navigate(`/reports/${encodeURIComponent(run_id)}`);
    },
  });

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (tickers.length > 0 && tickers.length <= MAX_COMPANIES && !run.isPending) run.mutate();
  };

  return (
    <section className="rounded-lg border border-line bg-surface px-4 py-3.5">
      <h2 className="mb-2.5 text-[13.5px] font-semibold">
        <Term k="card_new_report">New report</Term>
      </h2>
      <form onSubmit={submit} className="grid gap-3">
        <div className="flex flex-wrap items-start gap-3">
          <label htmlFor={`${id}-tickers`} className="grid gap-1 text-[12px] text-muted">
            Tickers
            <input
              id={`${id}-tickers`}
              value={text}
              onChange={(event) => setText(event.target.value)}
              placeholder="NVDA, or NVDA AMD to compare"
              autoComplete="off"
              spellCheck={false}
              className={`${FIELD} h-8 w-64 text-[13px] text-ink`}
            />
          </label>
          <label htmlFor={`${id}-question`} className="grid min-w-[260px] flex-1 gap-1 text-[12px] text-muted">
            Question (optional)
            <textarea
              id={`${id}-question`}
              value={question}
              onChange={(event) => setQuestion(event.target.value)}
              maxLength={2000}
              rows={2}
              placeholder="Leave empty for a full analysis, or ask one thing: how dependent is revenue on a few customers?"
              className={`${FIELD} resize-y py-1.5 text-[13px] text-ink`}
            />
          </label>
        </div>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <button
            type="submit"
            disabled={tickers.length === 0 || tickers.length > MAX_COMPANIES || run.isPending}
            className={PRIMARY}
          >
            {run.isPending ? "Starting…" : tickers.length > 1 ? "Generate comparison" : "Generate report"}
          </button>
          <CostNote />
        </div>
        {tickers.length > MAX_COMPANIES ? (
          <p className="text-caution">A report compares at most {MAX_COMPANIES} companies.</p>
        ) : null}
        {run.isError ? (
          <p role="alert" className="text-caution">
            {run.error instanceof TypeError ? "The API does not answer. Once it runs again, see Reports for whether this one was started." : run.error.message}
          </p>
        ) : null}
      </form>
    </section>
  );
}
