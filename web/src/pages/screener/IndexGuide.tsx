import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";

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
 * follows a build that is running, and starts one on request.
 */
export function IndexGuide({ reason }: { reason: string }) {
  const queryClient = useQueryClient();
  const status = useQuery({
    ...marketStatus,
    // Follow a running build; stay quiet otherwise
    refetchInterval: (query) => (query.state.data?.refresh.state === "running" ? 3000 : false),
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

  const refresh = status.data?.refresh;
  const running = refresh?.state === "running";
  return (
    <section className="rounded-lg border border-line bg-surface px-5 py-4">
      <h2 className="text-[14px] font-semibold">The company index is not ready</h2>
      <p className="mt-1 text-muted">{reason}</p>

      {status.isError ? (
        <p className="mt-3">
          {status.error.message} Start the database with <code>docker compose up -d --wait</code>, then run{" "}
          <code>uv run finlens db-init</code>.
        </p>
      ) : null}

      {refresh ? (
        <div className="mt-3">
          {running ? (
            <p role="status">
              Building the index: {STAGES[refresh.stage ?? ""] ?? refresh.stage ?? "starting"}. Started {when(refresh.started_at)}. The
              companies appear here when it is done.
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
    </section>
  );
}
