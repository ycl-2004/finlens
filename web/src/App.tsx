import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter, Link, NavLink, Route, Routes } from "react-router";

import { TermNotes } from "./glossary/Term";
import { ScreenerPage } from "./pages/ScreenerPage";
import { StatusPage } from "./pages/StatusPage";

// No automatic retry: a refused upstream (Yahoo's cooldown, a stopped API) is shown, not hammered.
const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } },
});

const tab = ({ isActive }: { isActive: boolean }) =>
  `rounded-sm outline-none hover:text-ink focus-visible:underline ${isActive ? "text-ink" : "text-muted"}`;

function NotFound() {
  return (
    <p className="text-muted">
      No page at this address. <Link className="text-accent" to="/">Back to the start</Link>
    </p>
  );
}

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <TermNotes>
        <BrowserRouter>
          <header className="border-b border-line bg-surface">
            <div className="mx-auto flex max-w-[1320px] items-baseline gap-6 px-6 py-3">
              <Link to="/" className="text-[15px] font-semibold tracking-tight">
                FinLens
              </Link>
              <nav aria-label="Pages of the site" className="flex gap-4">
                <NavLink to="/" end className={tab}>
                  Companies
                </NavLink>
                <NavLink to="/status" className={tab}>
                  Status
                </NavLink>
              </nav>
            </div>
          </header>
          <main className="mx-auto max-w-[1320px] px-6 py-5">
            <Routes>
              <Route index element={<ScreenerPage />} />
              <Route path="status" element={<StatusPage />} />
              <Route path="*" element={<NotFound />} />
            </Routes>
          </main>
        </BrowserRouter>
      </TermNotes>
    </QueryClientProvider>
  );
}
