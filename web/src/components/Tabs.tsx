type Props<Id extends string> = {
  /** What the tabs divide, for a screen reader. */
  label: string;
  tabs: readonly (readonly [id: Id, label: string])[];
  active: Id;
  onPick: (id: Id) => void;
};

export function Tabs<Id extends string>({ label, tabs, active, onPick }: Props<Id>) {
  return (
    <div role="tablist" aria-label={label} className="flex gap-4 border-b border-line">
      {tabs.map(([id, text]) => (
        <button
          key={id}
          type="button"
          role="tab"
          aria-selected={active === id}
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
