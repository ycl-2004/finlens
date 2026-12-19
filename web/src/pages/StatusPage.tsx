import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";

import { health as healthQuery, marketStatus } from "../api/queries";
import { ApiUnreachable } from "../components/Notice";
import { count, DASH, when } from "../format";

function Card({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="rounded-lg border border-line bg-surface px-4 py-3">
      <h2 className="mb-2 text-[13.5px] font-semibold">{title}</h2>
      {children}
    </section>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex justify-between gap-4 border-b border-line/60 py-1.5 last:border-0">
      <dt className="shrink-0 text-muted">{label}</dt>
      <dd className="min-w-0 break-words text-right tabular-nums">{children}</dd>
    </div>
  );
}

/** What the API and the company index are doing, read from the two status routes. */
export function StatusPage() {
  const health = useQuery(healthQuery);
  const market = useQuery(marketStatus);

  if (health.isPending) return <p className="text-muted">Checking the API…</p>;
  if (health.isError) return <ApiUnreachable />;

  const index = market.data;
  return (
    <div className="grid gap-3.5 md:grid-cols-2">
      <Card title="API">
        <dl>
          <Row label="Status">{health.data.status ?? DASH}</Row>
          <Row label="Version">{health.data.version ?? DASH}</Row>
        </dl>
      </Card>
      <Card title="Company index">
        {index ? (
          <dl>
            <Row label="Companies">{count(index.snapshot.companies)}</Row>
            <Row label="Prices as of">{index.snapshot.as_of_date ?? DASH}</Row>
            <Row label="Last checked">{when(index.snapshot.checked_at)}</Row>
            <Row label="Refresh">
              {index.refresh.state}
              {index.refresh.stage ? ` \u00b7 ${index.refresh.stage}` : ""}
            </Row>
            {index.refresh.error ? <Row label="Last error">{index.refresh.error}</Row> : null}
            <Row label="Next scheduled refresh">{when(index.next_scheduled_at)}</Row>
          </dl>
        ) : (
          <p className="text-muted">{market.isPending ? "Loading…" : "The company index is not available."}</p>
        )}
      </Card>
    </div>
  );
}
