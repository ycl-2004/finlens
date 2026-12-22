# SEC data coverage

[← README](../README.md)

How many US-listed companies can FinLens analyze from SEC data alone? The company index of 2026-12-22 runs FinLens's own parsers over SEC's bulk `companyfacts.zip` (published 2026-12-19), statement data sets and 10-K pages for the companies in SEC's ticker list: **10,314 tickers belonging to 7,935 companies** (some companies list several share classes).

| Coverage | Companies | Share | What FinLens gets from SEC |
| :--- | ---: | ---: | :--- |
| **Full** | 2,493 | 31.4% | A 10-K for a fiscal year ending within the last 18 months, at least 3 fiscal years, TTM revenue and net income, and all 8 core inputs: revenue, operating income, net income, operating cash flow, capex, equity, cash, total debt |
| **Partial** | 2,341 | 29.5% | Current 10-K data, but at least one core input or the TTM is missing, so some ratios or the DCF stay blank |
| **Stale** | 181 | 2.3% | 10-K data exists, but the latest fiscal year ended before 2025-06-22 |
| **None** | 2,920 | 36.8% | No 10-K financial statements FinLens can read |

- **Why Partial** (a company can miss several): no capex 1,402, no TTM 1,236, no operating income 1,076 (banks such as `JPM` and `BAC`, drugmakers such as `PFE`, `LLY`, `JNJ`), no revenue 1,021, no cash 416, fewer than 3 years 350, no operating cash flow 149, no net income 125, no equity 93, no total debt 23.
- **Why None**: 977 have no XBRL financial data on SEC at all (`SPY` and other funds, OTC foreign ADRs); 757 are foreign issuers reporting US GAAP on 20-F/40-F (`ASML`, `SONY`, `BABA`) and 410 report IFRS (`TSM`, `SAP`), while FinLens reads only 10-K/10-Q; 410 have US GAAP facts but no 10-K annual yet (new listings with only 10-Qs, funds filing N-CSR, foreign issuers filing 6-K); 366 carry no US GAAP figures, only filing-fee, closed-end-fund or SPAC tags.
- **Field coverage** in the latest 10-K of the 4,834 current filers (Full + Partial): total debt 99.5%, equity 98.1%, net income 97.4%, operating cash flow 96.9%, cash 91.4%, revenue 78.9%, operating income 77.7%, capex 71.0%. Total debt is zero at 1,001 companies with positive equity: their balance sheet prints no debt line.
- Of the 15 benchmark companies, 13 are Full; `LLY` and `JNJ` are Partial (no operating-income line).
- Every import recalculates coverage. Query `/api/companies/categories` for the installed index.

## Candidate data sources

None of these is planned work. A live probe of the 15 benchmark companies on 2026-12-10 checked what each candidate source actually returns:

| Source | Today | What the probe found | Assessment |
| :--- | :--- | :--- | :--- |
| Earnings press releases (8-K exhibits) | Partial: only the main document of the latest 8-K is indexed | For 10 of 15 companies the latest 8-K was not an earnings release; all 15 earnings 8-Ks carry the press release as an exhibit, and `NVDA` also attaches CFO commentary | First to add: free, official, same SEC pipeline |
| Earnings call transcripts | Not available | SEC does not publish transcripts; free sources are scarce | Requires a data vendor, most of them paid |
| News | Not used | 10 headlines per company, no article text | Low value; 8-K filings already serve as official company news |
| Intraday prices | Daily bars only | 1-minute bars for the last 5 trading days, 390 per day | Real-time latency not verified: the probe ran after the close |
| Foreign issuers on 20-F / 40-F | Not supported (1,167 companies) | SEC has IFRS data for `TSM`, but only through FY2024 and with no quarterly data | Needs 20-F parsing and IFRS tag mapping |
| Listings outside the US (Taiwan, Hong Kong) | Not supported | Yahoo has daily prices; SEC has nothing | Close to a separate project; not planned |

**Parser gaps found in the same probe**: companies without an `OperatingIncomeLoss` line (banks, `LLY`, `JNJ`) get no operating income; total liabilities is blank when the `Liabilities` tag is absent (`AMD`, `AMZN`, `WMT`, `LLY`).
