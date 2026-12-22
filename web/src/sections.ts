/** What the numbered sections of a filing are about. The SEC fixes the numbers for each form. */
const NAMES: Record<string, Record<string, string>> = {
  "10-K": {
    Item1: "Business",
    Item1A: "Risk factors",
    Item1B: "Unresolved staff comments",
    Item1C: "Cybersecurity",
    Item2: "Properties",
    Item3: "Legal proceedings",
    Item4: "Mine safety",
    Item5: "Market for the shares",
    Item7: "Management's discussion (MD&A)",
    Item7A: "Market risk",
    Item8: "Financial statements",
    Item9: "Changes of auditor",
    Item9A: "Controls and procedures",
    Item9B: "Other information",
    Item9C: "Foreign inspections",
    Item10: "Directors and officers",
    Item11: "Executive pay",
    Item12: "Share ownership",
    Item13: "Related parties",
    Item14: "Auditor fees",
    Item15: "Exhibits and statements",
    Item16: "Summary",
  },
  // Both parts of a 10-Q count from 1, and an excerpt does not say which part it is from
  "10-Q": {
    Item1: "Financial statements or legal proceedings",
    Item1A: "Risk factors",
    Item2: "MD&A or share sales",
    Item3: "Market risk or defaults",
    Item4: "Controls or mine safety",
    Item5: "Other information",
    Item6: "Exhibits",
  },
  "8-K": {
    "Item1.01": "Material agreement",
    "Item2.02": "Results of operations",
    "Item2.03": "New debt",
    "Item5.02": "Directors and officers",
    "Item5.03": "Bylaws",
    "Item5.07": "Shareholder votes",
    "Item7.01": "Regulation FD disclosure",
    "Item8.01": "Other events",
    "Item9.01": "Exhibits",
  },
};

/** "Item1A" as "Item 1A · Risk factors". Without a form, only a name that every form shares is given. */
export function sectionName(section: string, form?: string): string {
  const label = section.replace(/^Item(?=\d)/, "Item ");
  const names = form
    ? [NAMES[form]?.[section]]
    : [...new Set(Object.values(NAMES).flatMap((byItem) => byItem[section] ?? []))];
  return names.length === 1 && names[0] ? `${label} · ${names[0]}` : label;
}
