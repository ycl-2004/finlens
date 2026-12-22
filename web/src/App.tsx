import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { lazy, Suspense } from "react";
import { BrowserRouter, Link, NavLink, Route, Routes, useLocation } from "react-router";

import { ErrorBoundary } from "./components/ErrorBoundary";
import { TermNotes } from "./glossary/Term";
import { ReportsPage } from "./pages/ReportsPage";
import { ScreenerPage } from "./pages/ScreenerPage";
import { StatusPage } from "./pages/StatusPage";

// Charts and the Markdown renderer are most of the code, and the first page needs neither
const CompanyPage = lazy(() => import("./pages/CompanyPage").then((m) => ({ default: m.CompanyPage })));
const ReportPage = lazy(() => import("./pages/ReportPage").then((m) => ({ default: m.ReportPage })));

// No automatic retry: a refused upstream (Yahoo's cooldown, a stopped API) is shown, not hammered.
const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } },
});

const tab = ({ isActive }: { isActive: boolean }) =>
  `rounded-sm outline-none hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent ${isActive ? "text-ink" : "text-muted"}`;

function NotFound() {
  return (
    <p className="text-muted">
      No page at this address.{" "}
      <Link className="text-accent" to="/">
        Back to the start
      </Link>
    </p>
  );
}

/** The page at the current address. One that fails leaves the header and its links working. */
function Pages() {
  const { pathname } = useLocation();
  return (
    <ErrorBoundary key={pathname}>
      <Routes>
        <Route index element={<ScreenerPage />} />
        <Route
          path="companies/:ticker"
          element={
            <Suspense fallback={<p className="py-8 text-muted">Loading company…</p>}>
              <CompanyPage />
            </Suspense>
          }
        />
        <Route path="reports" element={<ReportsPage />} />
        <Route
          path="reports/:runId"
          element={
            <Suspense fallback={<p className="py-8 text-muted">Loading report…</p>}>
              <ReportPage />
            </Suspense>
          }
        />
        <Route path="status" element={<StatusPage />} />
        <Route path="*" element={<NotFound />} />
      </Routes>
    </ErrorBoundary>
  );
}

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <TermNotes>
        <BrowserRouter>
          <header className="border-b border-line bg-surface">
            <div className="mx-auto flex max-w-[1320px] items-baseline gap-6 px-6 py-3">
              <Link
                to="/"
                className="rounded-sm text-[15px] font-semibold tracking-tight outline-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
              >
                FinLens
              </Link>
              <nav aria-label="Pages of the site" className="flex gap-4">
                <NavLink to="/" end className={tab}>
                  Companies
                </NavLink>
                <NavLink to="/reports" className={tab}>
                  Reports
                </NavLink>
                <NavLink to="/status" className={tab}>
                  Status
                </NavLink>
              </nav>
            </div>
          </header>
          <main className="mx-auto max-w-[1320px] px-6 py-5">
            <Pages />
          </main>
        </BrowserRouter>
      </TermNotes>
    </QueryClientProvider>
  );
}
