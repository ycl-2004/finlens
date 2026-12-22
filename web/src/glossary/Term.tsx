import * as Tooltip from "@radix-ui/react-tooltip";
import type { ReactElement, ReactNode } from "react";

import { type Entry, entryOf, TERMS, type TermKey } from "./terms";

/** One provider for the page: a short pause before the first note, none when moving on to the next label. */
export function TermNotes({ children }: { children: ReactNode }) {
  return (
    <Tooltip.Provider delayDuration={160} skipDelayDuration={300} disableHoverableContent>
      {children}
    </Tooltip.Provider>
  );
}

function Labelled({ label, fine, children }: { label: string; fine?: boolean; children: string }) {
  return (
    <p className={fine ? "mt-1.5 text-[12px] text-muted" : "mt-1.5"}>
      <span className="mr-2 text-[11.5px] text-faint">{label}</span>
      {children}
    </p>
  );
}

function Note({ k, titleOverride, extra }: { k: TermKey; titleOverride?: string; extra?: ReactNode }) {
  const term: Entry = TERMS[k];
  return (
    <>
      <p className="mb-1 flex flex-wrap items-baseline gap-x-2">
        <b className="text-[13px] font-semibold">{titleOverride ?? term.en}</b>
        <span className="text-muted">{term.zh}</span>
      </p>
      <p>{term.what}</p>
      {term.parts ? (
        <dl>
          {term.parts.map(entryOf).map((part) =>
            part ? (
              <div key={part.en} className="mt-1.5">
                <dt className="font-semibold">
                  {part.en}
                  <span className="ml-1.5 font-normal text-muted">{part.zh}</span>
                </dt>
                <dd>{part.what}</dd>
              </div>
            ) : null,
          )}
        </dl>
      ) : null}
      {term.read ? <Labelled label="怎么看">{term.read}</Labelled> : null}
      {term.calc ? (
        <Labelled label="怎么算" fine>
          {term.calc}
        </Labelled>
      ) : null}
      {extra}
    </>
  );
}

type Props = {
  /** The glossary entry to explain. */
  k: TermKey;
  /** The label. With `asChild`, one element that can take the keyboard focus (a button, a link). */
  children: ReactNode;
  asChild?: boolean;
  side?: "top" | "right" | "bottom" | "left";
  sideOffset?: number;
  /** Dynamic English heading for entries like `card_vs_spy` ("NVDA against SPY"). */
  titleOverride?: string;
  /** Lines for this one occurrence, shown under the entry. */
  extra?: ReactNode;
};

/**
 * A label that explains itself: the glossary note opens beside it while the pointer rests on it or it has
 * the keyboard focus, and the page shows nothing more until then.
 */
export function Term({ k, children, asChild = false, side = "bottom", sideOffset = 8, titleOverride, extra }: Props) {
  return (
    <Tooltip.Root>
      <Tooltip.Trigger asChild>
        {asChild ? (
          (children as ReactElement)
        ) : (
          <span
            tabIndex={0}
            className="cursor-help rounded-sm decoration-faint decoration-dotted underline-offset-[3px] outline-none hover:underline focus-visible:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
          >
            {children}
          </span>
        )}
      </Tooltip.Trigger>
      <Tooltip.Portal>
        <Tooltip.Content
          side={side}
          align="start"
          lang="zh-CN"
          sideOffset={sideOffset}
          collisionPadding={8}
          className="pointer-events-none z-50 w-max max-w-[348px] rounded-lg border border-line bg-surface px-3.5 py-3 text-left text-[12.5px] font-normal leading-[1.6] whitespace-normal text-ink shadow-[0_8px_28px_rgba(26,31,54,0.14)]"
        >
          <Note k={k} titleOverride={titleOverride} extra={extra} />
        </Tooltip.Content>
      </Tooltip.Portal>
    </Tooltip.Root>
  );
}
