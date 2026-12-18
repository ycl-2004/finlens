import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter, Link, Route, Routes } from "react-router";

import { StatusPage } from "./pages/StatusPage";

// No automatic retry: a refused upstream (Yahoo's cooldown, a stopped API) is shown, not hammered.
const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } },
});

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
      <BrowserRouter>
        <header className="border-b border-line bg-surface">
          <div className="mx-auto flex max-w-[1240px] items-center px-6 py-3">
            <Link to="/" className="text-[15px] font-semibold tracking-tight">
              FinLens
            </Link>
          </div>
        </header>
        <main className="mx-auto max-w-[1240px] px-6 py-5">
          <Routes>
            <Route index element={<StatusPage />} />
            <Route path="*" element={<NotFound />} />
          </Routes>
        </main>
      </BrowserRouter>
    </QueryClientProvider>
  );
}
