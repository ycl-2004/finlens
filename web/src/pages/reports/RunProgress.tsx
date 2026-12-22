import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useState } from "react";

import { answer, api } from "../../api/client";
import { runStatus, type RunStatus } from "../../api/queries";
import { SECONDARY } from "../../components/buttons";
import { clock } from "../../format";
import { StepList } from "./StepList";
import { stepsOf } from "./steps";
import { useRunStream } from "./useRunStream";

function Elapsed({ since }: { since: string }) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  return <span className="tabular-nums">{clock(now - Date.parse(since))}</span>;
}

/** A report being written: its steps as they end, the time gone by and the way to stop it. */
export function RunProgress({ status }: { status: RunStatus }) {
  const queryClient = useQueryClient();
  const id = status.run_id;
  // The status, the saved report and every list of reports change together
  const refresh = useCallback(() => void queryClient.invalidateQueries({ queryKey: ["runs"] }), [queryClient]);
  const { events, connected } = useRunStream(id, true, refresh);

  const cancel = useMutation({
    mutationFn: () => answer(api.POST("/api/runs/{run_id}/cancel", { params: { path: { run_id: id } } })),
    onSuccess: (stopped) => queryClient.setQueryData(runStatus(id).queryKey, stopped),
    // It ended or began saving in the meantime: the status says which
    onError: refresh,
  });

  return (
    <section aria-label="Progress" className="rounded-lg border border-line bg-surface px-4 py-3.5">
      <header className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-[13.5px] font-semibold">
          {status.refresh ? "Writing a new version" : "Writing the report"}
          {status.started_at ? (
            <span className="ml-2.5 font-normal text-muted">
              <Elapsed since={status.started_at} />
            </span>
          ) : null}
        </h2>
        <button
          type="button"
          onClick={() => cancel.mutate()}
          disabled={cancel.isPending || status.state === "saving"}
          className={SECONDARY}
        >
          {cancel.isPending ? "Stopping…" : "Stop"}
        </button>
      </header>
      <StepList steps={stepsOf(events)} live />
      <p className="mt-3 text-[12px] text-muted">
        {connected
          ? "You can leave this page; the report is written all the same. Stopping does not refund model calls already made."
          : "The connection to the API was lost. Trying again…"}
      </p>
    </section>
  );
}
