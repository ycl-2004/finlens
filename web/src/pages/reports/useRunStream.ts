import { useEffect, useState } from "react";

import type { TraceEvent } from "./steps";

/**
 * The steps of a running report, as they end. The server sends them all again on every connection, so a
 * reload or a dropped connection loses nothing. `onEnd` must keep its identity between renders; it is called
 * when the run is over or the server no longer knows it, and the run's status then says which.
 */
export function useRunStream(runId: string, active: boolean, onEnd: () => void) {
  const [events, setEvents] = useState<readonly TraceEvent[]>([]);
  const [connected, setConnected] = useState(true);

  useEffect(() => {
    if (!active) return;
    const source = new EventSource(`/api/runs/${encodeURIComponent(runId)}/stream`);
    const end = () => {
      source.close();
      onEnd();
    };
    source.addEventListener("open", () => {
      setEvents([]);
      setConnected(true);
    });
    source.addEventListener("trace", (message: MessageEvent<string>) => {
      const event = JSON.parse(message.data) as TraceEvent;
      setEvents((now) => [...now, event]);
    });
    source.addEventListener("done", end);
    // One name for two things: the server's own "error" event has data, a failed connection has none
    source.addEventListener("error", (event) => {
      if (event instanceof MessageEvent || source.readyState === EventSource.CLOSED) end();
      else setConnected(false);
    });
    return () => source.close();
  }, [runId, active, onEnd]);

  return { events, connected };
}
