/**
 * Filing excerpts cited in a report. The writer puts an excerpt's ID in brackets,
 * "[NVDA:10-K:2026-02-25:Item1A:000]", rarely several with a semicolon between them.
 * The page shows a number instead, the same one wherever that excerpt is cited.
 */

const ID = String.raw`[A-Z0-9.-]+:(?:10-K|10-Q|8-K):[^\];,]+`;
const CITED = new RegExp(String.raw`\[(${ID}(?:[;,]\s*${ID})*)\]`, "g");
const LINK = "#source-";

const idsIn = (inside: string) => inside.split(/[;,]\s*/).map((id) => id.trim());

/** The number of each cited excerpt, counted in reading order from 1. */
export function numberSources(...texts: string[]): Map<string, number> {
  const numbers = new Map<string, number>();
  for (const text of texts) {
    for (const [, inside = ""] of text.matchAll(CITED)) {
      for (const id of idsIn(inside)) if (!numbers.has(id)) numbers.set(id, numbers.size + 1);
    }
  }
  return numbers;
}

/** Markdown in which each cited ID is a link that `sourceOf` can read back. */
export const linkSources = (markdown: string, numbers: ReadonlyMap<string, number>) =>
  markdown.replace(CITED, (_, inside: string) =>
    idsIn(inside)
      .map((id) => `[${numbers.get(id) ?? "?"}](${LINK}${encodeURIComponent(id)})`)
      .join(""),
  );

/** The excerpt ID behind a link that `linkSources` wrote; null for any other link. */
export const sourceOf = (href: string | undefined): string | null =>
  href?.startsWith(LINK) ? decodeURIComponent(href.slice(LINK.length)) : null;
