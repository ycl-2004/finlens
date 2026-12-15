"""Async SEC EDGAR Submissions API client for fetching and cleaning 10-K, 10-Q, and 8-K text."""

from __future__ import annotations

import asyncio
import re
import warnings
from datetime import date
from typing import Any, Literal

import httpx
from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning

from finlens.domain.schemas import CompanyIdentity, FilingDocument
from finlens.providers.sec_edgar import SecEdgarProvider

SEC_SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
SEC_ARCHIVE_DOC_URL = (
    "https://www.sec.gov/Archives/edgar/data/{cik_int}/{accession_nodash}/{primary_doc}"
)

FilingForm = Literal["10-K", "10-Q", "8-K"]

# Longest cleaned filing text kept, about 150,000 words: the 10-Ks of large non-financial issuers
# run to 200,000 to 520,000 characters. What a longer filing has beyond this is not indexed.
MAX_FILING_CHARS = 1_000_000


def clean_sec_filing_html(raw_html: str) -> str:
    """Strip XBRL hidden tags, scripts, styles, and collapse whitespace from SEC HTML."""
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
        soup = BeautifulSoup(raw_html, "lxml")

    for tag in soup(["script", "style", "noscript", "ix:header", "ix:hidden"]):
        tag.decompose()

    # Preserve table cell readability with subtle spacing
    raw_text = soup.get_text(separator="\n")
    lines = [re.sub(r"[ \t\u00a0]+", " ", ln).strip() for ln in raw_text.splitlines()]
    non_empty = [ln for ln in lines if ln]
    cleaned = "\n".join(non_empty)
    return re.sub(r"\n{3,}", "\n\n", cleaned).strip()


def extract_recent_filing_metadata(
    *,
    payload: dict[str, Any],
    forms: tuple[FilingForm, ...] = ("10-K", "10-Q", "8-K"),
    limit_per_form: dict[FilingForm, int] | None = None,
) -> list[dict[str, Any]]:
    """Extract normalized recent filing pointers from SEC `submissions/CIK*.json`."""
    recent = payload.get("filings", {}).get("recent", {})
    if not isinstance(recent, dict):
        return []

    form_list = recent.get("form", [])
    acc_list = recent.get("accessionNumber", [])
    filing_dates = recent.get("filingDate", [])
    report_dates = recent.get("reportDate", [])
    primary_docs = recent.get("primaryDocument", [])

    default_limits: dict[str, int] = {"10-K": 2, "10-Q": 2, "8-K": 2}
    limits: dict[str, int] = (
        {str(k): v for k, v in limit_per_form.items()} if limit_per_form else default_limits
    )
    counts: dict[str, int] = {f: 0 for f in forms}
    selected: list[dict[str, Any]] = []

    n = min(len(form_list), len(acc_list), len(filing_dates), len(primary_docs))
    for i in range(n):
        raw_form = str(form_list[i]).strip()
        if raw_form not in forms:
            continue
        if counts[raw_form] >= limits.get(raw_form, 1):
            continue
        primary_doc = str(primary_docs[i]).strip()
        if not primary_doc:
            continue
        r_date_str = str(report_dates[i]).strip() if i < len(report_dates) else ""
        selected.append(
            {
                "form": raw_form,
                "accession_number": str(acc_list[i]).strip(),
                "filing_date": date.fromisoformat(str(filing_dates[i])[:10]),
                "report_date": date.fromisoformat(r_date_str[:10])
                if len(r_date_str) >= 10
                else None,
                "primary_document": primary_doc,
            }
        )
        counts[raw_form] += 1
        if all(counts[f] >= limits.get(f, 1) for f in forms):
            break

    return selected


class SecFilingTextProvider:
    """Async SEC EDGAR filing text downloader obeying SEC User-Agent & rate-limit rules."""

    def __init__(
        self,
        *,
        user_agent: str,
        rate_limit_rps: float = 8.0,
        timeout_seconds: float = 30.0,
        sec_provider: SecEdgarProvider | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        if not user_agent.strip():
            raise ValueError("SEC EDGAR requires a non-empty User-Agent header.")
        self._user_agent = user_agent.strip()
        self._min_interval = 1.0 / max(rate_limit_rps, 0.5)
        self._last_request_ts = 0.0
        self._rate_lock = asyncio.Lock()
        self._timeout = timeout_seconds
        self._external_client = client
        self._sec_provider = sec_provider or SecEdgarProvider(
            user_agent=user_agent,
            rate_limit_rps=rate_limit_rps,
            timeout_seconds=timeout_seconds,
            client=client,
        )

    async def _throttle(self) -> None:
        await self._sec_provider.throttle()

    async def _get(self, url: str) -> httpx.Response:
        await self._throttle()
        headers = {
            "User-Agent": self._user_agent,
            "Accept-Encoding": "gzip, deflate",
        }
        if self._external_client is not None:
            resp = await self._external_client.get(url, headers=headers, timeout=self._timeout)
            resp.raise_for_status()
            return resp
        async with httpx.AsyncClient(timeout=self._timeout, follow_redirects=True) as client:
            resp = await client.get(url, headers=headers)
            resp.raise_for_status()
            return resp

    async def fetch_recent_filing_metadata(
        self,
        ticker: str,
        *,
        forms: tuple[FilingForm, ...] = ("10-K", "10-Q", "8-K"),
        limit_per_form: dict[FilingForm, int] | None = None,
    ) -> tuple[CompanyIdentity, list[dict[str, Any]]]:
        """Resolve the issuer and list its newest filing pointers (one request, no documents)."""
        identity = await self._sec_provider.resolve_company(ticker)
        sub_resp = await self._get(SEC_SUBMISSIONS_URL.format(cik=identity.cik))
        metadata_list = extract_recent_filing_metadata(
            payload=sub_resp.json(),
            forms=forms,
            limit_per_form=limit_per_form,
        )
        return identity, metadata_list

    async def fetch_filing_documents(
        self,
        identity: CompanyIdentity,
        metadata_list: list[dict[str, Any]],
        *,
        max_chars_per_doc: int = MAX_FILING_CHARS,
    ) -> list[FilingDocument]:
        """Download and clean the primary documents behind already-listed filing pointers."""
        cik_int = str(int(identity.cik))
        docs: list[FilingDocument] = []
        for meta in metadata_list:
            acc = str(meta["accession_number"])
            acc_nodash = acc.replace("-", "")
            primary_doc = str(meta["primary_document"])
            doc_url = SEC_ARCHIVE_DOC_URL.format(
                cik_int=cik_int,
                accession_nodash=acc_nodash,
                primary_doc=primary_doc,
            )
            doc_resp = await self._get(doc_url)
            cleaned = await asyncio.to_thread(clean_sec_filing_html, doc_resp.text)
            if not cleaned:
                continue
            if max_chars_per_doc > 0 and len(cleaned) > max_chars_per_doc:
                cleaned = cleaned[:max_chars_per_doc]

            form_val: FilingForm = meta["form"]
            docs.append(
                FilingDocument(
                    ticker=identity.ticker,
                    cik=identity.cik,
                    accession_number=acc,
                    filing_type=form_val,
                    filing_date=meta["filing_date"],
                    report_date=meta["report_date"],
                    primary_document=primary_doc,
                    source_url=doc_url,
                    text=cleaned,
                )
            )
        return docs

    async def fetch_recent_filings(
        self,
        ticker: str,
        *,
        forms: tuple[FilingForm, ...] = ("10-K", "10-Q", "8-K"),
        limit_per_form: dict[FilingForm, int] | None = None,
        max_chars_per_doc: int = MAX_FILING_CHARS,
    ) -> tuple[CompanyIdentity, list[FilingDocument]]:
        """Download and clean recent 10-K/10-Q/8-K filings for a US equity ticker."""
        identity, metadata_list = await self.fetch_recent_filing_metadata(
            ticker, forms=forms, limit_per_form=limit_per_form
        )
        docs = await self.fetch_filing_documents(
            identity, metadata_list, max_chars_per_doc=max_chars_per_doc
        )
        return identity, docs
