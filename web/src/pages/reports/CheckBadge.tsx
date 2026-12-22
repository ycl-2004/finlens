import type { components } from "../../api/schema";
import { Term } from "../../glossary/Term";
import type { TermKey } from "../../glossary/terms";

type Status = components["schemas"]["RunSummary"]["verification_status"];

const LOOKS: Record<Status, readonly [term: TermKey, label: string, look: string]> = {
  verified: ["check_verified", "Verified", "border-line text-ink"],
  flagged: ["check_flagged", "Reviewed", "border-caution-line bg-caution-surface text-caution"],
  // A draft on its way back to the writer; a saved report never has it
  needs_revision: ["check_flagged", "Reviewed", "border-caution-line bg-caution-surface text-caution"],
  skipped: ["check_skipped", "Not checked", "border-line text-faint"],
  unknown: ["check_unknown", "Unknown", "border-line text-faint"],
};

/** How the check of a report ended, and how many findings it left when that is known. */
export function CheckBadge({ status, findings }: { status: Status; findings?: number }) {
  const [term, label, look] = LOOKS[status];
  return (
    <Term k={term} asChild>
      <span
        tabIndex={0}
        className={`inline-block cursor-help rounded-full border px-2 text-[11.5px] leading-[18px] whitespace-nowrap outline-none focus-visible:border-accent ${look}`}
      >
        {label}
        {findings ? ` \u00b7 ${findings} to check` : ""}
      </span>
    </Term>
  );
}
