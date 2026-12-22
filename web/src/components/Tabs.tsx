import type { KeyboardEvent, ReactNode } from "react";

type Props<Id extends string> = {
  /** Ties the tabs to their panel; unique on the page. */
  name: string;
  /** What the tabs divide, for a screen reader. */
  label: string;
  tabs: readonly (readonly [id: Id, label: string])[];
  active: Id;
  onPick: (id: Id) => void;
};

const tabId = (name: string, id: string) => `${name}-tab-${id}`;
const panelId = (name: string) => `${name}-panel`;

/** A row of tabs, one Tab stop: the arrow keys, Home and End move between them. */
export function Tabs<Id extends string>({ name, label, tabs, active, onPick }: Props<Id>) {
  const onKeyDown = (event: KeyboardEvent) => {
    // Alt+Left and Cmd+Left are the browser's Back
    if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
    const now = tabs.findIndex(([id]) => id === active);
    const last = tabs.length - 1;
    const next = { ArrowRight: now === last ? 0 : now + 1, ArrowLeft: now === 0 ? last : now - 1, Home: 0, End: last }[
      event.key
    ];
    const target = next === undefined ? undefined : tabs[next];
    if (!target) return;
    event.preventDefault();
    onPick(target[0]);
    document.getElementById(tabId(name, target[0]))?.focus();
  };
  return (
    <div role="tablist" aria-label={label} onKeyDown={onKeyDown} className="flex gap-4 border-b border-line">
      {tabs.map(([id, text]) => (
        <button
          key={id}
          id={tabId(name, id)}
          type="button"
          role="tab"
          aria-selected={active === id}
          aria-controls={panelId(name)}
          tabIndex={active === id ? 0 : -1}
          onClick={() => onPick(id)}
          className={`-mb-px border-b-2 pb-2 text-[13px] font-medium outline-none focus-visible:outline-2 focus-visible:outline-accent ${
            active === id ? "border-accent text-ink" : "border-transparent text-muted hover:text-ink"
          }`}
        >
          {text}
        </button>
      ))}
    </div>
  );
}

/** What the active tab of the `Tabs` with this `name` shows. */
export function TabPanel({ name, active, children }: { name: string; active: string; children: ReactNode }) {
  return (
    <div role="tabpanel" id={panelId(name)} aria-labelledby={tabId(name, active)} className="grid min-w-0 grid-cols-1 gap-3.5">
      {children}
    </div>
  );
}
