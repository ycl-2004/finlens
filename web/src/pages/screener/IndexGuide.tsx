import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useEffect, useState } from "react";
import { useNavigate } from "react-router";

import { answer, api } from "../../api/client";
import { marketStatus } from "../../api/queries";
import { when } from "../../format";

/** What a refresh is doing, for each stage the API names. */
const STAGES: Record<string, string> = {
  checking: "checking what is already there",
  downloading: "downloading the SEC and Nasdaq files (about 1.7 GB)",
  computing: "computing the figures of every company",
  publishing: "saving the index",
};

const BUTTON =
  "h-8 rounded-md bg-accent px-3 font-medium text-white outline-none hover:brightness-95 focus-visible:ring-2 focus-visible:ring-accent/40 disabled:opacity-60";

/**
 * Shown in place of the table while the API has no company index to search: says what is missing,
 * follows a build that is running, starts one on request, and lets the reader jump directly to a ticker.
 */
export function IndexGuide({ reason }: { reason: string }) {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [directTicker, setDirectTicker] = useState("");

  const status = useQuery({
    ...marketStatus,
    // Follow a running build (or another process holding the lock); stay quiet otherwise
    refetchInterval: (query) => {
      const refresh = query.state.data?.refresh;
      return refresh?.state === "running" || refresh?.stage === "busy" ? 3000 : false;
    },
  });
  const build = useMutation({
    mutationFn: () => answer(api.POST("/api/companies/refresh")),
    onSuccess: (refresh) =>
      queryClient.setQueryData(marketStatus.queryKey, (now) => (now ? { ...now, refresh } : now)),
  });

  const ready = (status.data?.snapshot.companies ?? 0) > 0;
  useEffect(() => {
    // The index appeared: let the page ask for the companies again
    if (ready) void queryClient.invalidateQueries({ queryKey: ["companies", "search"] });
  }, [ready, queryClient]);

  const openTicker = (event: FormEvent) => {
    event.preventDefault();
    const cleaned = directTicker.trim().toUpperCase();
    if (!cleaned) return;
    void navigate(`/companies/${encodeURIComponent(cleaned)}`);
  };

  const refresh = status.data?.refresh;
  const running = refresh?.state === "running";
  const busyElsewhere = refresh?.stage === "busy";
  const statusErrDifferent = status.isError && status.error.message !== reason;

  return (
    <section className="rounded-lg border border-line bg-surface px-5 py-4">
      <h2 className="text-[14px] font-semibold">The company index is not ready</h2>
      <p className="mt-1 text-muted">{reason}</p>

      {status.isError ? (
        <p className="mt-3">
          {statusErrDifferent ? `${status.error.message} ` : ""}Start the database with{" "}
          <code>docker compose up -d --wait</code>, then run <code>uv run finlens db-init</code>.
        </p>
      ) : null}

      {refresh ? (
        <div className="mt-3">
          {running ? (
            <p role="status">
              Building the index: {STAGES[refresh.stage ?? ""] ?? refresh.stage ?? "starting"}. Started {when(refresh.started_at)}. The
              companies appear here when it is done.
            </p>
          ) : busyElsewhere ? (
            <p role="status">
              Another FinLens process is currently building the company index. The companies appear here when it finishes.
            </p>
          ) : (
            <>
              {refresh.state === "failed" ? <p className="mb-2 text-caution">The last build failed: {refresh.error}</p> : null}
              <button type="button" className={BUTTON} disabled={build.isPending} onClick={() => build.mutate()}>
                {refresh.state === "failed" ? "Try again" : "Build the company index"}
              </button>
              <p className="mt-2 text-[12px] text-muted">
                Downloads about 1.7 GB of public SEC and Nasdaq files and computes the screening figures of every listed company. No
                model is called and nothing is charged.
              </p>
            </>
          )}
          {build.isError ? <p className="mt-2 text-caution">The build did not start: {build.error.message}</p> : null}
        </div>
      ) : null}

      <form onSubmit={openTicker} className="mt-4 flex flex-wrap items-center gap-2 border-t border-hairline pt-3.5">
        <label htmlFor="direct-ticker" className="text-[12.5px] text-muted">
          Or open a company directly
        </label>
        <input
          id="direct-ticker"
          type="text"
          maxLength={12}
          placeholder="e.g. NVDA, AAPL, BRK.B"
          value={directTicker}
          onChange={(event) => setDirectTicker(event.target.value)}
          className="h-8 w-44 rounded-md border border-line bg-surface px-2.5 uppercase outline-none focus-visible:border-accent"
        />
        <button
          type="submit"
          disabled={!directTicker.trim()}
          className="h-8 rounded-md border border-line bg-surface px-3 font-medium text-ink outline-none hover:bg-hover focus-visible:border-accent disabled:opacity-40"
        >
          Open
        </button>
      </form>
    </section>
  );
}
