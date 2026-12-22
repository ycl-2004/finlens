import { createContext, type ReactNode, useContext, useMemo } from "react";
import Markdown, { type Components, type Options } from "react-markdown";
import remarkGfm from "remark-gfm";

import { linkSources, sourceOf } from "./citations";

type Props = {
  markdown: string;
  /** The number of each cited excerpt, see `numberSources`. */
  numbers: ReadonlyMap<string, number>;
  /** Excerpts that were really retrieved; a citation of any other is marked. */
  known: ReadonlySet<string>;
  selected: string | null;
  onSource: (chunkId: string) => void;
};

// "~$3B" is an estimate, not the start of struck-out text
const PLUGINS: Options["remarkPlugins"] = [[remarkGfm, { singleTilde: false }]];
const CELL = "border-b border-hairline px-2.5 py-1.5 text-left align-top first:pl-0 last:pr-0";

/**
 * What the citations need to know. It reaches them by context: were it part of `COMPONENTS`, each
 * selection would build every citation anew and take the keyboard focus off the one just used.
 */
const Citing = createContext<Omit<Props, "markdown"> | null>(null);

function Citation({ href, children }: { href?: string; children?: ReactNode }) {
  const citing = useContext(Citing);
  const id = sourceOf(href);
  // Nothing in a memo has a web address of its own: a link the model wrote is not followed
  if (id === null || citing === null) return <span>{children}</span>;
  const { numbers, known, selected, onSource } = citing;
  const number = numbers.get(id);
  const found = known.has(id);
  return (
    <button
      type="button"
      onClick={() => onSource(id)}
      disabled={!found}
      aria-label={found ? `Source ${number}` : `Source ${number}, not among the retrieved excerpts`}
      title={found ? id : `${id} was not retrieved`}
      className={`mx-px inline-block min-w-[17px] rounded px-1 align-[1px] text-[10.5px] leading-[15px] font-semibold tabular-nums outline-none focus-visible:outline-2 focus-visible:outline-accent ${
        !found
          ? "bg-caution-surface text-caution"
          : selected === id
            ? "bg-accent text-white"
            : "bg-accent/10 text-accent hover:bg-accent/20"
      }`}
    >
      {children}
    </button>
  );
}

const COMPONENTS: Components = {
  // The page has its own title, so the memo's headings start one level lower
  h1: ({ children }) => <h2 className="mt-5 mb-2 text-[17px] font-semibold tracking-[-0.01em] first:mt-0">{children}</h2>,
  h2: ({ children }) => <h3 className="mt-5 mb-2 text-[15px] font-semibold first:mt-0">{children}</h3>,
  h3: ({ children }) => <h4 className="mt-4 mb-1.5 text-[13.5px] font-semibold first:mt-0">{children}</h4>,
  p: ({ children }) => <p className="my-2.5 max-w-[78ch] first:mt-0 last:mb-0">{children}</p>,
  ul: ({ children }) => <ul className="my-2.5 max-w-[78ch] list-disc space-y-1.5 pl-5">{children}</ul>,
  ol: ({ children }) => <ol className="my-2.5 max-w-[78ch] list-decimal space-y-1.5 pl-5">{children}</ol>,
  hr: () => <hr className="my-4 border-line" />,
  code: ({ children }) => <code className="rounded bg-page px-1 font-mono text-[12px]">{children}</code>,
  table: ({ children }) => (
    <div className="my-3 overflow-x-auto">
      <table className="border-collapse text-[12.5px] tabular-nums">{children}</table>
    </div>
  ),
  th: ({ children }) => <th className={`${CELL} border-line font-medium text-muted`}>{children}</th>,
  td: ({ children }) => <td className={CELL}>{children}</td>,
  a: Citation,
  // An address the model wrote is not loaded either
  img: () => null,
};

/** The memo as written. Raw HTML in it stays text, and a cited excerpt shows as its number. */
export function ReportText({ markdown, ...citing }: Props) {
  const linked = useMemo(() => linkSources(markdown, citing.numbers), [markdown, citing.numbers]);
  return (
    <Citing value={citing}>
      <div className="text-[13.5px] leading-[1.65]">
        <Markdown remarkPlugins={PLUGINS} components={COMPONENTS}>
          {linked}
        </Markdown>
      </div>
    </Citing>
  );
}
