import createClient from "openapi-fetch";

import type { paths } from "./schema";

/** The one HTTP client. Request and response types come from the generated API contract. */
export const api = createClient<paths>({
  baseUrl: window.location.origin,
  // Looked up per call, so a test can put its own `fetch` in place
  fetch: (request) => globalThis.fetch(request),
});
