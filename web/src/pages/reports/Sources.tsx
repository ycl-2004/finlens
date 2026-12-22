import { useEffect, useRef } from "react";

import type { components } from "../../api/schema";
import { Term } from "../../glossary/Term";
import { sectionName } from "../../sections";

type Schemas = components["schemas"];

type Props = {
  chunks: readonly Schemas["FilingChunk"][];
  citations: readonly Schemas["CitationClaim"][];
  numbers: ReadonlyMap<string, number>;
  selected: string | null;
  onSelect: (chunkId: string | null) => void;
};

/** The filing excerpts the writer was given: the cited ones by number, then the rest. */
export function Sources({ chunks, citations, numbers, selected, onSelect }: Props) {
  const open = useRef<HTMLLIElement>(null);
  useEffect(() => {
    if (selected !== null) open.current?.scrollIntoView({ block: "nearest" });
  }, [selected]);

  const place = (chunk: Schemas["FilingChunk"]) => numbers.get(chunk.chunk_id) ?? Infinity;
  const ordered = [...chunks].sort((a, b) => (place(a) === place(b) ? 0 : place(a) - place(b)));

  return (
    <section
      aria-label="Sources"
      className="rounded-lg border border-line bg-surface lg:max-h-[calc(100vh-2rem)] lg:overflow-y-auto"
    >
      <h2 className="border-b border-line px-4 py-2.5 text-[13.5px] font-semibold">
        <Term k="report_sources" side="left">
          Sources
        </Term>
      </h2>
      {ordered.length === 0 ? (
        <p className="px-4 py-4 text-muted">No filing excerpts were retrieved for this report.</p>
      ) : (
        <ul className="divide-y divide-hairline">
          {ordered.map((chunk) => {
            const isOpen = selected === chunk.chunk_id;
            const number = numbers.get(chunk.chunk_id);
            const statements = citations.filter((claim) => claim.chunk_id === chunk.chunk_id);
            return (
              <li key={chunk.chunk_id} ref={isOpen ? open : undefined} className={isOpen ? "bg-hover" : undefined}>
                <button
                  type="button"
                  aria-expanded={isOpen}
                  onClick={() => onSelect(isOpen ? null : chunk.chunk_id)}
                  className="flex w-full items-baseline gap-2.5 px-4 py-2.5 text-left outline-none hover:bg-hover focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent"
                >
                  <span
                    className={`min-w-[17px] shrink-0 rounded px-1 text-center text-[10.5px] leading-[15px] font-semibold tabular-nums ${
                      number === undefined ? "text-faint" : isOpen ? "bg-accent text-white" : "bg-accent/10 text-accent"
                    }`}
                  >
                    {number ?? "–"}
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block text-[12.5px] font-medium">
                      {chunk.ticker} {chunk.filing_type} · {sectionName(chunk.section, chunk.filing_type)}
                    </span>
                    <span className="block text-[11.5px] text-muted">
                      Filed {chunk.filing_date}
                      {number === undefined ? " · not cited in the text" : ""}
                    </span>
                    {isOpen ? null : (
                      <span className="mt-0.5 line-clamp-2 text-[12px] text-faint">{chunk.content}</span>
                    )}
                  </span>
                </button>
                {isOpen ? (
                  <div className="px-4 pb-3.5">
                    {statements.map((claim, index) => (
                      <p key={index} className="mb-2 border-l-2 border-accent/40 pl-2.5 text-[12px] text-muted">
                        The writer cites it for: {claim.statement}
                      </p>
                    ))}
                    <p className="text-[12.5px] leading-[1.6] whitespace-pre-wrap">{chunk.content}</p>
                    <p className="mt-2 font-mono text-[11px] break-all text-faint">{chunk.chunk_id}</p>
                  </div>
                ) : null}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
