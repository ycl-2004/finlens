import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { vi } from "vitest";

import { TermNotes } from "../glossary/Term";

/** What the API answers to a request, or a thrown error for an API that is not there. */
export type Api = (url: URL, request: Request) => unknown;

let address = "";
function Address() {
  const { pathname, search } = useLocation();
  address = pathname + search;
  return null;
}

/**
 * Render a page as the app does, at `route`, against a stand-in API.
 * Pass `path` (e.g. `"/companies/:ticker"`) when testing a parameterized route.
 */
export function showPage(page: ReactElement, api: Api, route = "/", path = "*") {
  const requests: URL[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (request: Request) => {
      const url = new URL(request.url);
      requests.push(url);
      const body = await api(url, request);
      return body instanceof Response ? body : Response.json(body);
    }),
  );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const { unmount } = render(
    <QueryClientProvider client={client}>
      <TermNotes>
        <MemoryRouter initialEntries={[route]}>
          <Address />
          <Routes>
            <Route path={path} element={page} />
            <Route path="*" element={null} />
          </Routes>
        </MemoryRouter>
      </TermNotes>
    </QueryClientProvider>,
  );
  return { requests, address: () => address, unmount };
}

export const refused = (status: number, detail: string) => Response.json({ detail }, { status });
