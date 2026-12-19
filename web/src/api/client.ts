import createClient from "openapi-fetch";

import type { paths } from "./schema";

/** The one HTTP client. Request and response types come from the generated API contract. */
export const api = createClient<paths>({
  baseUrl: window.location.origin,
  // Looked up per call, so a test can put its own `fetch` in place
  fetch: (request) => globalThis.fetch(request),
});

/** The API answered, and refused: `status` and the reason it gave. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    reason: string,
  ) {
    super(reason);
  }
}

function reasonIn(body: unknown): string | null {
  if (typeof body !== "object" || body === null || !("detail" in body)) return null;
  const { detail } = body;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) => (typeof item === "object" && item !== null && "msg" in item && typeof item.msg === "string" ? item.msg : null))
      .filter((msg): msg is string => msg !== null);
    if (messages.length > 0) return messages.join("; ");
  }
  return null;
}

/** The body of a successful answer; an `ApiError` for any other. A request that gets no answer rejects as `fetch` does. */
export async function answer<T>(call: Promise<{ data?: T; error?: unknown; response: Response }>): Promise<T> {
  const { data, error, response } = await call;
  if (data === undefined) {
    throw new ApiError(response.status, reasonIn(error) ?? `The API answered ${response.status}.`);
  }
  return data;
}
