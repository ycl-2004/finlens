import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";

import { answer, api, ApiError } from "../../api/client";
import type { components } from "../../api/schema";
import { Notice } from "../../components/Notice";
import { count } from "../../format";
import { Term } from "../../glossary/Term";

type FilingType = components["schemas"]["FilingChunk"]["filing_type"];
const FORMS: readonly FilingType[] = ["10-K", "10-Q", "8-K"];
const PAGE_LIMIT = 20;

const CONTROL = "h-8 rounded-md border border-line bg-surface px-2.5 outline-none focus-visible:border-accent";
const PAGER =
  "h-7 rounded-md border border-line bg-surface px-2.5 outline-none hover:text-ink focus-visible:border-accent disabled:opacity-40";

const isForm = (value: string | null): value is FilingType =>
  value !== null && (FORMS as readonly string[]).includes(value);

/** Local SEC filing browser reading PostgreSQL `filing_chunks` only (never triggers ingest or LLM calls). */
export function FilingsTab({ ticker }: { ticker: string }) {
  const [params, setParams] = useSearchParams();
  const rawForm = params.get("filing_type");
  const filingType: FilingType | undefined = isForm(rawForm) ? rawForm : undefined;
  const section = params.get("section") || undefined;
  const q = params.get("q") ?? "";
  const rawPage = Number(params.get("page"));
  const pageNum = Number.isInteger(rawPage) && rawPage > 0 ? rawPage : 1;

  const [text, setText] = useState(q);
  const [copiedId, setCopiedId] = useState<string | null>(null);

  useEffect(() => {
    setText((now) => (now.trim() === q ? now : q));
  }, [q]);

  const updateParams = (patch: Record<string, string | undefined>, replace = false) => {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        next.set("tab", "filings");
        for (const [k, v] of Object.entries(patch)) {
          if (v) next.set(k, v);
          else next.delete(k);
        }
        return next;
      },
      { replace },
    );
  };

  useEffect(() => {
    const trimmed = text.trim();
    if (trimmed === q) return;
    const timer = setTimeout(() => updateParams({ q: trimmed || undefined, page: undefined }, true), 250);
    return () => clearTimeout(timer);
  }, [text, q]);

  const query = useQuery({
    queryKey: ["companies", ticker, "filings", { filingType, section, q: q || undefined, pageNum }],
    queryFn: () =>
      answer(
        api.GET("/api/companies/{ticker}/filings", {
          params: {
            path: { ticker },
            query: {
              filing_type: filingType,
              section,
              q: q || undefined,
              limit: PAGE_LIMIT,
              offset: (pageNum - 1) * PAGE_LIMIT,
            },
          },
        }),
      ),
    placeholderData: keepPreviousData,
  });

  if (query.isError) {
    const message = query.error instanceof ApiError ? query.error.message : "Filing index unavailable.";
    return (
      <Notice>
        {message} Start PostgreSQL with <code>docker compose up -d --wait</code> and run <code>uv run finlens db-init</code>.
      </Notice>
    );
  }

  const data = query.data;
  if (query.isPending || !data) {
    return <p className="py-8 text-muted">Loading indexed filings…</p>;
  }

  const indexedTotal = data.indexed_total ?? 0;
  if (indexedTotal === 0) {
    return (
      <section className="rounded-lg border border-line bg-surface px-5 py-4">
        <h2 className="text-[14px] font-semibold">
          <Term k="sec_filings">No filings indexed for {ticker}</Term>
        </h2>
        <p className="mt-1 text-muted">
          The filing browser reads only local excerpts stored in PostgreSQL and never downloads or embeds automatically.
        </p>
        <p className="mt-3 text-[12.5px]">
          Index the latest 10-K, 10-Q and 8-K locally (free, no model call):{" "}
          <code className="rounded bg-page px-1.5 py-0.5 font-mono text-[12px]">uv run finlens ingest {ticker}</code>
        </p>
      </section>
    );
  }

  const availableForms = data.available_filing_types ?? [];
  const availableSections = data.available_sections ?? [];
  const filingDates = data.filing_dates ?? {};
  const filtered = Boolean(filingType || section || q);
  const first = data.items.length ? data.offset + 1 : 0;
  const last = data.offset + data.items.length;

  const copyId = async (chunkId: string) => {
    try {
      await navigator.clipboard.writeText(chunkId);
      setCopiedId(chunkId);
      setTimeout(() => setCopiedId((cur) => (cur === chunkId ? null : cur)), 1500);
    } catch {
      // Clipboard API unavailable in non-secure or headless contexts
    }
  };

  return (
    <div className="grid gap-3">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <input
          type="search"
          aria-label="Search filing text"
          placeholder="Search filing text (English)"
          maxLength={256}
          value={text}
          onChange={(event) => setText(event.target.value)}
          className={`${CONTROL} w-64`}
        />
        <div role="group" aria-label="Filing type" className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            aria-pressed={!filingType}
            onClick={() => updateParams({ filing_type: undefined, section: undefined, page: undefined })}
            className={`h-8 rounded-md border px-2.5 outline-none focus-visible:border-accent ${
              !filingType ? "border-accent bg-accent/10 text-ink" : "border-line bg-surface text-muted hover:text-ink"
            }`}
          >
            All forms
          </button>
          {FORMS.map((form) => {
            const available = availableForms.includes(form);
            const on = filingType === form;
            const dt = filingDates[form];
            return (
              <button
                key={form}
                type="button"
                aria-pressed={on}
                disabled={!available && !on}
                onClick={() => updateParams({ filing_type: on ? undefined : form, section: undefined, page: undefined })}
                className={`h-8 rounded-md border px-2.5 outline-none focus-visible:border-accent disabled:opacity-40 ${
                  on ? "border-accent bg-accent/10 text-ink" : "border-line bg-surface text-muted hover:text-ink"
                }`}
              >
                {form}
                {dt ? <span className="ml-1.5 text-[11px] text-faint">{dt}</span> : null}
              </button>
            );
          })}
        </div>
        <select
          aria-label="Section"
          value={section ?? ""}
          onChange={(event) => updateParams({ section: event.target.value || undefined, page: undefined })}
          className={`${CONTROL} max-w-[200px]`}
        >
          <option value="">All sections</option>
          {availableSections.map((sec) => (
            <option key={sec} value={sec}>
              {sec}
            </option>
          ))}
        </select>
        {filtered ? (
          <button
            type="button"
            onClick={() => {
              setText("");
              updateParams({ filing_type: undefined, section: undefined, q: undefined, page: undefined });
            }}
            className="text-accent outline-none hover:underline focus-visible:underline"
          >
            Clear
          </button>
        ) : null}
      </div>

      <section className="rounded-lg border border-line bg-surface">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-4 py-2.5">
          <p aria-live="polite" className="text-[12.5px]">
            <span className="font-semibold">{count(data.total)}</span> {data.total === 1 ? "excerpt" : "excerpts"}
            {filtered ? <span className="ml-2 text-muted">of {count(indexedTotal)} indexed</span> : null}
          </p>
          {data.total > PAGE_LIMIT ? (
            <nav aria-label="Filing pages" className="flex items-center gap-2 text-muted">
              <span className="tabular-nums">
                {count(first)}–{count(last)}
              </span>
              <button
                type="button"
                className={PAGER}
                disabled={pageNum <= 1}
                onClick={() => updateParams({ page: pageNum > 2 ? String(pageNum - 1) : undefined })}
              >
                Previous
              </button>
              <button
                type="button"
                className={PAGER}
                disabled={last >= data.total}
                onClick={() => updateParams({ page: String(pageNum + 1) })}
              >
                Next
              </button>
            </nav>
          ) : null}
        </div>

        {data.items.length === 0 ? (
          <p className="px-4 py-8 text-center text-muted">
            {data.total > 0 ? "No excerpts on this page." : "No filing excerpts match these filters."}
          </p>
        ) : (
          <ul className={`divide-y divide-hairline ${query.isPlaceholderData ? "opacity-60" : ""}`}>
            {data.items.map((chunk) => (
              <li key={chunk.chunk_id} className="px-4 py-3.5">
                <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2 text-[12px]">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="rounded-full border border-line px-2 py-0.5 text-[11px] font-medium">
                      {chunk.filing_type}
                    </span>
                    <span className="font-medium text-ink">{chunk.section}</span>
                    <span className="text-muted">{chunk.filing_date}</span>
                    <span className="text-faint">{chunk.token_count} tokens</span>
                  </div>
                  <button
                    type="button"
                    onClick={() => void copyId(chunk.chunk_id)}
                    title="Copy citation chunk ID"
                    className="rounded px-1.5 py-0.5 font-mono text-[11px] text-muted outline-none hover:bg-page hover:text-ink focus-visible:outline-2 focus-visible:outline-accent"
                  >
                    {copiedId === chunk.chunk_id ? "Copied" : chunk.chunk_id}
                  </button>
                </div>
                <p className="max-w-[82ch] text-[12.5px] leading-[1.6] whitespace-pre-wrap text-ink">{chunk.content}</p>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
