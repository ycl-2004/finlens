import { count } from "../format";

const BUTTON =
  "h-7 rounded-md border border-line bg-surface px-2.5 outline-none hover:text-ink focus-visible:border-accent disabled:opacity-40";

type Props = {
  /** What the pages hold, for a screen reader. */
  label: string;
  page: number;
  size: number;
  /** Rows on this page. */
  shown: number;
  total: number;
  onPage: (page: number) => void;
};

/** Which rows are on the page, and the way to the ones before and after. Nothing when all fit on one page. */
export function Pager({ label, page, size, shown, total, onPage }: Props) {
  if (total <= size) return null;
  const before = (page - 1) * size;
  const last = shown > 0 ? before + shown : 0;
  return (
    <nav aria-label={label} className="flex items-center gap-2 text-muted">
      <span className="tabular-nums">
        {count(shown > 0 ? before + 1 : 0)}–{count(last)}
      </span>
      <button type="button" className={BUTTON} disabled={page <= 1} onClick={() => onPage(page - 1)}>
        Previous
      </button>
      <button type="button" className={BUTTON} disabled={before + size >= total} onClick={() => onPage(page + 1)}>
        Next
      </button>
    </nav>
  );
}
