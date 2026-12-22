import type { components } from "../../api/schema";
import { Term } from "../../glossary/Term";
import type { TermKey } from "../../glossary/terms";

type Verification = components["schemas"]["VerificationResult"];

const GROUPS = [
  ["unverified_numeric", "finding_figures", "Figure list"],
  ["unverified_prose_numeric", "finding_text", "Report text"],
  ["unverified_citations", "finding_citations", "Citations"],
] as const satisfies readonly (readonly [keyof Verification, TermKey, string])[];

/** How many figures and citations the check left open. */
export const findingCount = (result: Verification) =>
  GROUPS.reduce((sum, [field]) => sum + (result[field] ?? []).length, 0);

/** What the check could not back, in the words it gives. */
export function Findings({ result }: { result: Verification }) {
  if (findingCount(result) === 0) return null;
  return (
    <section
      aria-label="To check"
      className="rounded-lg border border-caution-line bg-caution-surface px-4 py-3 text-caution"
    >
      <h2 className="text-[13.5px] font-semibold">
        <Term k="findings">To check before you rely on this report</Term>
      </h2>
      {GROUPS.map(([field, term, label]) => {
        const items = result[field] ?? [];
        return items.length === 0 ? null : (
          <div key={field} className="mt-2">
            <h3 className="text-[12px] font-medium">
              <Term k={term}>{label}</Term> ({items.length})
            </h3>
            <ul className="mt-0.5 list-disc space-y-0.5 pl-5 text-[12.5px] text-ink">
              {items.map((item, index) => (
                <li key={index} className="break-words">
                  {item}
                </li>
              ))}
            </ul>
          </div>
        );
      })}
    </section>
  );
}
