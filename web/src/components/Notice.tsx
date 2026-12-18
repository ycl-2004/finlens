import type { ReactNode } from "react";

/** Something the reader has to act on. Amber, not red: nothing on these pages is an emergency. */
export function Notice({ children }: { children: ReactNode }) {
  return (
    <div role="alert" className="rounded-lg border border-caution-line bg-caution-surface px-4 py-3 text-caution">
      {children}
    </div>
  );
}

export function ApiUnreachable() {
  return (
    <Notice>
      The API does not answer at this address. Start it with <code>uv run finlens serve</code>.
    </Notice>
  );
}
