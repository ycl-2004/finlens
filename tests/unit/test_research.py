"""Offline regressions for verification, typed chart payloads and forecasting."""

from __future__ import annotations

import asyncio
import json
import re
from datetime import date
from pathlib import Path
from typing import Any, ClassVar

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from finlens.agents.graph import FinLensOrchestrator
from finlens.agents.llm_client import ReplayLLMClient
from finlens.agents.reports import ReportConflictError, ReportJob, ReportJobs
from finlens.api.app import create_app
from finlens.api.deps import AppRuntime, serialize_run_state
from finlens.config import Settings
from finlens.domain.attribution import issuer_passages
from finlens.domain.charts import price_history
from finlens.domain.history import (
    CompanyFreshness,
    RefreshRejectedError,
    ReportPeriods,
    ReportRequest,
    validate_replacement,
)
from finlens.domain.schemas import (
    FilingChunk,
    MetricValue,
    NumericClaim,
    PriceBar,
    Provenance,
)
from finlens.domain.verifier import relabel_raw_dollar_claims, verify_report_claims
from finlens.evals.metrics import score_expected_metrics
from finlens.evals.run_eval import FrozenSnapshotProviders, load_eval_questions
from finlens.providers.market_data import YFinanceMarketProvider
from finlens.rag.embeddings import DeterministicHashEmbedder
from finlens.rag.retriever import HybridFilingRetriever

pytestmark = pytest.mark.unit
DATA = Path(__file__).resolve().parents[2] / "evals" / "dataset"


def _metric(name: str, value: float) -> MetricValue:
    return MetricValue(
        name=name,
        value=value,
        unit="pct",
        period="FY2026",
        provenance=Provenance(
            source="computed", identifier=f"computed:{name}:{value}", as_of_date=date(2026, 1, 1)
        ),
    )


@pytest.mark.parametrize("layout", ["{} | {}", "{} (FY2026) | {} (FY2025)", None])
def test_peer_swap_fails_even_with_correct_claims(layout: str | None) -> None:
    question = next(
        q for q in load_eval_questions(DATA / "sp500_golden_100.jsonl") if q.question_id == "Q066"
    )
    targets = question.expected_metrics
    ledger = {m.metric_key: _metric(m.metric_key.split(":")[1], m.expected_value) for m in targets}
    claims = [
        NumericClaim(
            claim_text=k,
            source_metric_id=k,
            metric_name=v.name,
            reported_value=v.value,
            unit=v.unit,
        )
        for k, v in ledger.items()
    ]
    for swapped in (False, True):
        left, right = ("AMD", "NVDA") if swapped else ("NVDA", "AMD")
        if layout:
            # A header names its columns even when it also carries a period
            text = f"| Metric | {layout.format(left, right)} |\n| --- | --- | --- |\n| Gross margin | 71.07% | 49.52% |\n| FCF margin | 44.77% | 19.44% |"
        else:
            text = f"{left} gross margin was 71.07% and FCF margin 44.77%. {right} gross margin was 49.52% and FCF margin 19.44%."
        result = verify_report_claims(
            numeric_claims=claims,
            citation_claims=[],
            ground_truth_metrics=ledger,
            retrieved_chunks=[],
            report_markdown=text,
            required_tickers=question.tickers,
        )
        assert result.status == ("needs_revision" if swapped else "verified")
        for sidecar in (claims, []):
            assert score_expected_metrics(
                expected_targets=targets, numeric_claims=sidecar, report_markdown=text
            ) == (0 if swapped else 4, 4)


@pytest.mark.parametrize(
    ("year_end", "quarter_end", "shown"),
    [
        ("2025-12-31", "2026-09-30", "2026-09-30"),
        ("2026-09-30", "2026-09-30", "2026-09-30"),  # Q4 ends with the year
        ("2025-12-31", "2014-09-30", None),  # the last quarters tagged, long superseded
    ],
)
def test_a_quarter_before_the_latest_year_end_is_not_where_the_data_stops(
    year_end: str, quarter_end: str, shown: str | None
) -> None:
    payload = {
        "annual_history": {"JPM": [{"period_end": year_end}]},
        "quarterly_history": {"JPM": [{"period_end": quarter_end}]},
    }
    freshness = CompanyFreshness(
        ticker="JPM", catalog_fy_end=None, **ReportPeriods.read(payload, "JPM").model_dump()
    )
    assert freshness.model_dump(mode="json")["reported_quarter_end"] == shown


@pytest.mark.parametrize("number", [0, 5, 50, 95, 99, 100])
def test_no_blanket_round_number_exemption(number: int) -> None:
    result = verify_report_claims(
        numeric_claims=[],
        citation_claims=[],
        ground_truth_metrics={},
        retrieved_chunks=[],
        report_markdown=f"Gross margin was {number}%.",
    )
    assert result.status == "needs_revision"


def test_parallel_table_cells_with_digits_are_not_headers() -> None:
    result = verify_report_claims(
        numeric_claims=[],
        citation_claims=[],
        ground_truth_metrics={},
        retrieved_chunks=[],
        report_markdown="| NVDA gross margin 40 percent | AMD gross margin 60 percent |",
        required_tickers=["NVDA", "AMD"],
    )
    assert len(result.unverified_prose_numeric) == 2


def test_a_table_header_is_checked_under_its_own_labels() -> None:
    result = verify_report_claims(
        numeric_claims=[],
        citation_claims=[],
        ground_truth_metrics={"NVDA:gross_margin_pct": _metric("gross_margin_pct", 71.07)},
        retrieved_chunks=[],
        report_markdown="| NVDA 71.07% | AMD 60% |\n| --- | --- |\n| 71.07% | 71.07% |",
        required_tickers=["NVDA", "AMD"],
    )
    assert [f.split("'")[1] for f in result.unverified_prose_numeric] == ["60%", "71.07%"]
    assert all(" for AMD " in f for f in result.unverified_prose_numeric)


def test_a_spread_backs_a_figure_about_either_company() -> None:
    ledger = {
        "NVDA:gross_margin_pct": _metric("gross_margin_pct", 71.07),
        "AMD:gross_margin_pct": _metric("gross_margin_pct", 49.52),
        "NVDA_vs_AMD:peer_spread_gross_margin_pp": _metric("peer_spread_gross_margin_pp", 21.55),
        "NVDA_vs_INTC:peer_spread_gross_margin_pp": _metric("peer_spread_gross_margin_pp", 30.0),
    }

    def unbacked(text: str) -> int:
        result = verify_report_claims(
            numeric_claims=[],
            citation_claims=[],
            ground_truth_metrics=ledger,
            retrieved_chunks=[],
            report_markdown=text,
            required_tickers=["NVDA", "AMD"],
        )
        return len(result.unverified_prose_numeric)

    assert unbacked("NVDA gross margin of 71.07% is 21.55% above the peer.") == 0
    assert unbacked("AMD trails by 21.55%.") == 0
    assert unbacked("AMD trails by 30.0%.") == 1  # a spread with another company


def _read_for(text: str, tickers: str) -> dict[str, str]:
    """Each percentage in `text` with the company it is read for, and the alternative if any."""
    found: dict[str, str] = {}
    for passage in issuer_passages(text, tickers.split()):
        for figure in re.findall(r"\d+(?:\.\d+)?%", passage.text):
            found[figure] = " or ".join(
                filter(None, [passage.owner or "nobody", passage.alternative])
            )
    return found


@pytest.mark.parametrize(
    ("tickers", "text", "read_for"),
    [
        # The name may stand after its figure
        (
            "AAPL GOOGL",
            "Latest quarter revenue growth is 11.72% for AAPL and 24.65% for GOOGL.",
            {"11.72%": "AAPL", "24.65%": "GOOGL"},
        ),
        # A contrast that names a company; what follows it may belong to either side
        (
            "NVDA AVGO",
            "NVDA's ROE was 101.49% versus 31.05% for AVGO, with a net margin of 55.60%.",
            {"101.49%": "NVDA", "31.05%": "AVGO", "55.60%": "NVDA or AVGO"},
        ),
        # A contrast that names none: the other company, or a second figure of the subject
        (
            "V MA",
            "V leads on annualized return (24.77% vs 16.26%) and drawdown (17.18% vs 18.48%).",
            {"24.77%": "V", "16.26%": "MA or V", "17.18%": "V", "18.48%": "MA or V"},
        ),
        (
            "NVDA AMD INTC",
            "NVDA's margin was 71.07% versus 49.52%.",
            {"71.07%": "NVDA", "49.52%": "nobody or NVDA"},
        ),
        # The company a verb sets the subject over does not become the subject
        (
            "CRM MSFT",
            "CRM leads MSFT on gross margin (77.68% vs 67.94%).",
            {"77.68%": "CRM", "67.94%": "MSFT or CRM"},
        ),
        (
            "MA V",
            "MA's FCF margin of 52.33% exceeded V's FCF margin of 48.05%.",
            {"52.33%": "MA", "48.05%": "V"},
        ),
        (
            "AVGO NVDA",
            "AVGO closed the gap, with FCF margin of 44.22% above NVDA's 41.11%.",
            {"44.22%": "AVGO", "41.11%": "NVDA"},
        ),
        # A ticker in brackets names the company written before them
        (
            "V MA",
            "Visa (V) shows lower volatility (22.63%) than Mastercard (MA, 23.20%).",
            {"22.63%": "V", "23.20%": "MA"},
        ),
        # A sentence that names no company continues the one before it
        (
            "AAPL MSFT",
            "AAPL shows a 12.71% drawdown. Its shares sit 7.22% below their high; and at 77.04% of the range.",
            {"12.71%": "AAPL", "7.22%": "AAPL", "77.04%": "AAPL"},
        ),
        # A sentence that names only its second half, or only the other side of a contrast
        (
            "AAPL MSFT",
            "Its margin was 30.00%, while MSFT earned 40.00%.",
            {"30.00%": "AAPL", "40.00%": "MSFT"},
        ),
        (
            "NVDA AVGO",
            "Gross margin was 71.07% versus 67.77% for AVGO.",
            {"71.07%": "NVDA", "67.77%": "AVGO"},
        ),
        # "respectively" may list one figure per company, in the order they were named
        (
            "NVDA AVGO",
            "A DCF implies 22.7% downside for NVDA and 70.0% for AVGO, with WACC of 14.50% and 13.13%, respectively.",
            {"22.7%": "NVDA", "70.0%": "AVGO", "14.50%": "AVGO or NVDA", "13.13%": "AVGO"},
        ),
        # ... or two figures of the company the clause names
        (
            "NVDA AMD",
            "NVDA delivered a 71.07% gross margin and a 44.77% FCF margin, versus AMD at 49.52% and 19.44%, respectively.",
            {"71.07%": "NVDA", "44.77%": "NVDA", "49.52%": "AMD", "19.44%": "AMD or NVDA"},
        ),
        # "and" carries a contrast on, unless it brings in a company of its own
        (
            "V MA",
            "V's 24.77% return and 17.18% drawdown compare favorably with MA's 16.26% return and 18.48%.",
            {"24.77%": "V", "17.18%": "V", "16.26%": "MA", "18.48%": "MA or V"},
        ),
        (
            "NVDA AMD",
            "The model implies $95.56 for NVDA against a spot of $123.62 (22.70% downside) and $53.63 for AMD against a spot of $408.50 (86.87% downside).",
            {"22.70%": "NVDA", "86.87%": "AMD"},
        ),
        # Brackets right after the company a verb sets the subject over are about that company
        (
            "V MA",
            "MA (52.33%) leads V (48.05%) by 4.28 percentage points, and MA converts more (1.146x).",
            {"52.33%": "MA", "48.05%": "V or MA"},
        ),
        (
            "MSFT CRM",
            "CRM is the riskier name. Its volatility (48.75%) and drawdown (43.33%) all exceed MSFT's.",
            {"48.75%": "CRM", "43.33%": "CRM"},
        ),
        (
            "LLY JNJ",
            "LLY's VaR of 2.70% and 3.52% both exceed the corresponding JNJ figures of 2.12% and 2.16%.",
            {"2.70%": "LLY", "3.52%": "LLY", "2.12%": "JNJ", "2.16%": "LLY or JNJ"},
        ),
        # After "and" a named contrast may go on, or the sentence may be back on its subject
        (
            "AAPL GOOGL",
            "AAPL leads on operating margin at 33.01% versus GOOGL's 32.03% and on ROE at 142.26% versus 35.70%.",
            {
                "33.01%": "AAPL",
                "32.03%": "GOOGL",
                "142.26%": "GOOGL or AAPL",
                "35.70%": "GOOGL or AAPL",
            },
        ),
        # "below" sets a company against the one named right after it, and nothing else
        (
            "NVDA AMD",
            "AMD's margin of 19.44% is 25.33% below NVDA's, and the valuation discounts a lot at 99.30x. A DCF implies 86.87% below spot.",
            {"19.44%": "AMD", "25.33%": "AMD", "86.87%": "AMD"},
        ),
        (
            "AMZN WMT",
            "Both sit off their highs (10.82% below for AMZN, 8.24% below for WMT).",
            {"10.82%": "AMZN", "8.24%": "WMT"},
        ),
        # A figure before the name, in a clause that goes on to give the named company's own
        (
            "V MA",
            "V earned 24.77%. Its 17.18% drawdown sits next to MA's 18.48%.",
            {"24.77%": "V", "17.18%": "MA or V", "18.48%": "MA"},
        ),
        # "surpassed" sets the subject over the company it names, like "exceeds"
        (
            "LLY JNJ",
            "LLY's net margin surpassed JNJ on a TTM basis (22.74% versus 20.73%).",
            {"22.74%": "LLY", "20.73%": "JNJ or LLY"},
        ),
        # A bracket between a figure and the company named after it is about that company too
        (
            "V MA",
            "V is calmer: its VaR of 1.88% (CVaR 2.94%) compares with 2.12% (CVaR 3.14%) for MA.",
            {"1.88%": "V", "2.94%": "V", "2.12%": "MA", "3.14%": "MA"},
        ),
        (
            "NVDA AMD",
            "Operating margin was 60.38% (TTM 66.08%) for NVDA and 10.66% (TTM 17.72%) for AMD.",
            {"60.38%": "NVDA", "66.08%": "NVDA", "10.66%": "AMD", "17.72%": "AMD"},
        ),
        # ... unless the bracket names a company of its own
        (
            "NVDA AMD",
            "Gross margin was 49.52% (NVDA: 71.07%) for AMD.",
            {"49.52%": "AMD", "71.07%": "NVDA"},
        ),
        # A ticker alone in brackets says whose figure stands before it, and nothing more
        (
            "V MA",
            "Beta explains little of each stock's 22.63% (V) and **23.20%** (MA) volatility.",
            {"22.63%": "V", "23.20%": "MA"},
        ),
        (
            "V MA",
            "V leads on margin at 60.00% (V) vs 55.00% (MA), with a return of 24.77%.",
            {"60.00%": "V", "55.00%": "MA", "24.77%": "V"},
        ),
        # Stated about no company in particular
        (
            "COST WMT",
            "Both use shared assumptions (WACC 7.00%, growth 4.0%).",
            {"7.00%": "nobody", "4.0%": "nobody"},
        ),
    ],
)
def test_a_figure_is_read_for_the_company_its_clause_is_about(
    tickers: str, text: str, read_for: dict[str, str]
) -> None:
    assert _read_for(text, tickers) == read_for


def test_a_bare_contrast_holds_for_either_side_and_a_misplaced_figure_is_named() -> None:
    ledger = {
        "NVDA:gross_margin_pct": _metric("gross_margin_pct", 71.07),
        "NVDA:fcf_margin_pct": _metric("fcf_margin_pct", 44.77),
        "AMD:gross_margin_pct": _metric("gross_margin_pct", 49.52),
    }

    def check(text: str) -> Any:
        return verify_report_claims(
            numeric_claims=[],
            citation_claims=[],
            ground_truth_metrics=ledger,
            retrieved_chunks=[],
            report_markdown=text,
            required_tickers=["NVDA", "AMD"],
        )

    assert not check("NVDA gross margin was 71.07% versus 49.52%.").unverified_prose_numeric
    # Two figures of the subject set side by side
    assert not check("NVDA gross margin was 71.07% against 44.77%.").unverified_prose_numeric
    swapped = check("NVDA gross margin was 49.52% versus 71.07%.")
    assert [f.split("'")[1] for f in swapped.unverified_prose_numeric] == ["49.52%"]
    assert swapped.unverified_prose_numeric[0].endswith("It is backed for AMD.")
    assert "ticker in the same clause" in swapped.revision_feedback


def test_a_table_unit_is_not_taken_from_its_exceptions() -> None:
    chunk = FilingChunk(
        chunk_id="ACME:10-K:2026-11-03:Item8:003",
        ticker="ACME",
        cik="0000000001",
        filing_type="10-K",
        filing_date=date(2026, 11, 3),
        section="Item8",
        chunk_index=3,
        content=(
            "CONSOLIDATED BALANCE SHEETS (In millions, except number of shares, which are "
            "reflected in thousands, and par value) Total shareholders' equity 112,093 73,733"
        ),
        token_count=30,
    )

    def unbacked(text: str) -> int:
        result = verify_report_claims(
            numeric_claims=[],
            citation_claims=[],
            ground_truth_metrics={},
            retrieved_chunks=[chunk],
            report_markdown=text,
        )
        return len(result.unverified_prose_numeric)

    assert unbacked("Shareholders' equity was $112,093 million.") == 0
    assert unbacked("Shareholders' equity was $112.093 million.") == 1


@pytest.mark.parametrize(
    ("text", "unbacked"),
    [
        ("The 95% one-day historical VaR was 3.20%.", 0),
        ("Historical VaR (95%, 1-day) was 3.20%.", 0),
        ("VaR was 3.20% at the 99% confidence level.", 0),
        ("Gross margin was 95% while VaR was 3.20%.", 1),
        ("One-day historical value-at-risk was 3.20% of position value.", 0),
        ("Tail risk is 3.20% CVaR at the 95% level.", 0),
        ("Gross margin held at the 95% level while VaR was 3.20%.", 1),
        # The level is read with its sentence or table row, however the label is written
        ("| 1-day VaR, 95% (parametric) | 3.20% |", 0),
        ("The 95% conditional average loss (CVaR) is 3.20%.", 0),
        ("A single-day, 95%-confidence figure of 3.20%.", 0),
        ("The 95% **historical VaR is 3.20%** of value.", 0),
        ("On the worst 5% of days the loss ran deeper than the 3.20% VaR.", 0),
        ("Margins fell 5% on the worst days.", 1),
        ("Gross margin was 95%. VaR was 3.20%.", 1),
    ],
)
def test_a_confidence_level_is_exempt_only_as_a_var_label(text: str, unbacked: int) -> None:
    result = verify_report_claims(
        numeric_claims=[],
        citation_claims=[],
        ground_truth_metrics={"ACME:var_95_pct": _metric("var_95_pct", -3.2)},
        retrieved_chunks=[],
        report_markdown=text,
    )
    assert len(result.unverified_prose_numeric) == unbacked


def test_a_loss_metric_is_backed_by_its_size_and_a_signed_one_needs_a_direction() -> None:
    def usd(name: str, value: float) -> MetricValue:
        return _metric(name, value).model_copy(update={"unit": "USD"})

    ledger = {
        "ACME:max_drawdown_pct": _metric("max_drawdown_pct", -10.96),
        "ACME:var_95_parametric_pct": _metric("var_95_parametric_pct", -3.52),
        "ACME:dcf_upside_pct": _metric("dcf_upside_pct", -24.4),
        "ACME:net_debt_usd": usd("net_debt_usd", -2_137_000_000.0),
    }

    def unbacked(text: str) -> int:
        result = verify_report_claims(
            numeric_claims=[],
            citation_claims=[],
            ground_truth_metrics=ledger,
            retrieved_chunks=[],
            report_markdown=text,
        )
        return len(result.unverified_prose_numeric)

    assert unbacked("The worst stretch of the window came to 10.96%.") == 0
    assert unbacked("The parametric estimate of 3.52% is the more conservative one.") == 0
    assert unbacked("The model implies 24.4% downside.") == 0
    assert unbacked("The model implies 24.4%.") == 1
    assert unbacked("ACME holds a net-cash position of $2.14B.") == 0
    assert unbacked("ACME owes $2.14B.") == 1


def test_a_ratio_may_be_written_as_a_share_or_rounded_to_two_decimals() -> None:
    def ratio(name: str, value: float) -> MetricValue:
        return _metric(name, value).model_copy(update={"unit": "ratio"})

    ledger = {
        "ACME:fcf_to_net_income": ratio("fcf_to_net_income", 0.73489),
        "ACME:debt_to_equity": ratio("debt_to_equity", 0.091083),
        "ACME:net_debt_to_ebitda": ratio("net_debt_to_ebitda", -0.01604),
        "ACME:beta": ratio("beta", 0.5008),
    }

    def unbacked(text: str) -> int:
        result = verify_report_claims(
            numeric_claims=[],
            citation_claims=[],
            ground_truth_metrics=ledger,
            retrieved_chunks=[],
            report_markdown=text,
        )
        return len(result.unverified_prose_numeric)

    # One amount as a share of another reads as well in percent
    assert unbacked("Free cash flow came to 73.49% of net income.") == 0
    assert unbacked("Free cash flow came to 37.49% of net income.") == 1
    assert unbacked("Beta is 50.08%.") == 1  # not a share of anything
    # Two decimals identify a small ratio that rounds to one significant digit
    assert unbacked("Debt-to-equity is 0.09x.") == 0
    assert unbacked("Net debt to EBITDA is -0.02x.") == 0
    assert unbacked("Debt-to-equity is 0.08x.") == 1
    assert unbacked("Debt-to-equity is 0.1x.") == 1


def test_a_raw_dollar_claim_labelled_as_billions_takes_the_ledger_unit() -> None:
    ledger = {
        "ACME:revenue_usd": _metric("revenue_usd", 215_938_000_000.0).model_copy(
            update={"unit": "USD"}
        )
    }

    def claim(value: float, unit: Any) -> NumericClaim:
        return NumericClaim(
            claim_text="Revenue",
            metric_name="revenue_usd",
            reported_value=value,
            unit=unit,
            source_metric_id="ACME:revenue_usd",
        )

    claims, relabelled = relabel_raw_dollar_claims(
        [claim(215_938_000_000.0, "USD_B"), claim(215.938, "USD_B"), claim(215_938.0, "USD_B")],
        ledger,
    )
    assert relabelled == 1
    assert [(c.reported_value, c.unit) for c in claims] == [
        (215_938_000_000.0, "USD"),
        (215.938, "USD_B"),
        (215_938.0, "USD_B"),  # millions called billions: a wrong figure, left for the check
    ]
    result = verify_report_claims(
        numeric_claims=claims,
        citation_claims=[],
        ground_truth_metrics=ledger,
        retrieved_chunks=[],
        report_markdown="",
    )
    assert len(result.unverified_numeric) == 1


def test_each_occurrence_and_company_specific_evidence() -> None:
    result = verify_report_claims(
        numeric_claims=[],
        citation_claims=[],
        ground_truth_metrics={"ACME:revenue_yoy_pct": _metric("revenue_yoy_pct", 17.79)},
        retrieved_chunks=[],
        executive_summary="Revenue rose 17.79%.",
        report_markdown="Revenue fell 17.79%.",
    )
    assert len(result.unverified_prose_numeric) == 1
    rf = "ACME:risk_free_rate_pct"
    result = verify_report_claims(
        numeric_claims=[
            NumericClaim(
                claim_text="10Y",
                metric_name="risk_free_rate_pct",
                reported_value=4.25,
                unit="pct",
                source_metric_id=rf,
            )
        ],
        citation_claims=[],
        ground_truth_metrics={rf: _metric("risk_free_rate_pct", 4.25)},
        retrieved_chunks=[],
        required_tickers=["ACME"],
        require_claims_when_evidence_present=True,
    )
    assert result.status == "flagged" and "ACME" in result.unverified_numeric[0]


def test_refresh_can_change_excerpts_but_must_keep_both_issuers() -> None:
    def report(tickers: list[str]) -> dict[str, Any]:
        return {
            "run_id": "example",
            "query": "compare",
            "report": {
                "verification": {"status": "verified"},
                "mode": "peer_compare",
                "tickers": ["NVDA", "AMD"],
            },
            "errors": [],
            "retrieved_chunks": [{"chunk": {"ticker": t}} for t in tickers],
        }

    old = report(["NVDA", "AMD"])
    validate_replacement(old, report(["AMD", "NVDA"]))
    with pytest.raises(RefreshRejectedError, match="retained"):
        validate_replacement(old, report(["NVDA", "NVDA"]))
    updated = {
        **old,
        "quarterly_history": {"NVDA": [{"period_end": "2026-04-30"}]},
        "retrieved_chunks": [{"ticker": "NVDA"}, {"ticker": "AMD"}],
    }
    validate_replacement(old, updated)  # Legacy archives lack quarterly history.
    for history in ({}, {"NVDA": [{"period_end": "2026-01-31"}]}):
        with pytest.raises(RefreshRejectedError, match="older data for NVDA"):
            validate_replacement(updated, {**old, "quarterly_history": history})


async def test_all_retry_keys_of_a_joined_job_are_retained() -> None:
    jobs = ReportJobs()
    spec = ReportRequest(
        tickers=["NVDA"], query="forecast", mode="single_stock", enable_verifier=True
    )
    runs = []

    async def execute(job: ReportJob) -> None:
        runs.append(job.status.run_id)

    first = jobs.start(spec, execute, refresh_id=None, key="first")
    joined = jobs.start(spec, execute, refresh_id=None, key="joined")
    assert first is joined and first.task
    await first.task
    assert jobs.start(spec, execute, refresh_id=None, key="joined") is first
    alt = spec.model_copy(update={"query": "different"})
    jobs.start(alt, execute, refresh_id=None, key="new")
    with pytest.raises(ReportConflictError):
        jobs.start(alt, execute, refresh_id=None, key="joined")
    await asyncio.sleep(0)
    await jobs.close()
    assert len(runs) == 2


@pytest.fixture
def runtime() -> AppRuntime:
    providers = FrozenSnapshotProviders(json.loads((DATA / "eval_snapshot_15.json").read_text()))
    client = ReplayLLMClient(
        lambda node, *_: json.dumps(
            {"tickers": ["NVDA"], "mode": "single_stock"}
            if node == "planner"
            else {"executive_summary": "NVDA", "report_markdown": "NVDA operating trends"}
        )
    )
    orch = FinLensOrchestrator(
        llm_client=client,
        sec_provider=providers,
        market_provider=providers,
        macro_provider=providers,
        retriever=HybridFilingRetriever(embedder=DeterministicHashEmbedder(dimension=384)),
    )
    return AppRuntime(settings=Settings(), orchestrator=orch, llm_client=client)


def test_frozen_company_snapshot_quarters_and_negative_ttm(runtime: AppRuntime) -> None:
    with TestClient(create_app(runtime=runtime), base_url="http://localhost") as client:
        data = client.post("/api/companies/AMZN/snapshot").json()
        assert data["ground_truth_metrics"]["AMZN:ttm_free_cash_flow_usd"]["value"] < 0
        assert data["annual_history"]["AMZN"][-1]["free_cash_flow"] > 0
        assert not data["dcf_results"] and "non-positive" in str(data["worker_notes"])
        amzn = data["forecasts"]["AMZN"]
        assert amzn["skip"] == "ttm_fcf_not_positive" and amzn["scenarios"] is None
        nvda = client.post("/api/companies/NVDA/snapshot").json()
        seed = nvda["forecasts"]["NVDA"]
        assert seed["skip"] is None
        # The seed is a complete request: base repeats the snapshot's DCF, bear and bull surround it
        cases = client.post("/api/valuation/dcf/scenarios", json=seed["scenarios"]).json()
        assert cases["base"] == nvda["dcf_results"]["NVDA"]
        base, bear, bull = (cases[name]["inputs"] for name in ("base", "bear", "bull"))
        for case, step in ((bear, -1), (bull, 1)):
            assert case["fcf_growth_rate"] == pytest.approx(base["fcf_growth_rate"] + step * 0.03)
            assert case["wacc"] == pytest.approx(base["wacc"] - step * 0.01)
            assert case["terminal_growth_rate"] == base["terminal_growth_rate"]
        values = [cases[name]["implied_share_price"] for name in ("bear", "base", "bull")]
        assert values == sorted(values) and len(set(values)) == 3
        assert len(nvda["annual_history"]["NVDA"]) == 5
        quarters = nvda["quarterly_history"]["NVDA"]
        assert len(quarters) == 8 and quarters[-1]["period_end"] > quarters[0]["period_end"]
        assert "capex" in quarters[-1] and "source_tags" in quarters[-1]
        assert nvda["price_series"]["NVDA"][0]["spy_index"] == 100
        assert not runtime.runs and not runtime.llm_client.call_records


async def test_quarterly_series_survives_report_and_stream(runtime: AppRuntime) -> None:
    orch = runtime.orchestrator
    single = await orch.run(query="Analyze NVDA", tickers=["NVDA"], enable_verifier=False)
    report = serialize_run_state(single)
    assert len(report["quarterly_history"]["NVDA"]) == 8
    stream = [
        serialize_run_state(state)
        async for _, _, state in orch.stream_run(
            query="Analyze NVDA", tickers=["NVDA"], enable_verifier=False
        )
    ]
    assert stream[-1]["report"] and report["report"]
    for series in ("quarterly_history", "annual_history", "price_series"):
        assert stream[-1][series] == report[series]


def _bar(day: int, close: float) -> PriceBar:
    return PriceBar(
        trade_date=date(2026, 1, day),
        open=close,
        high=close,
        low=close,
        close=close,
        adj_close=close,
        volume=1,
    )


def test_index_alignment_and_missing_spy() -> None:
    bars = [_bar(1, 20), _bar(2, 10), _bar(3, 12), _bar(4, 13)]
    chart = price_history("TEST", "3mo", bars, [_bar(2, 200), _bar(4, 220)])
    assert chart.base_date == date(2026, 1, 2)
    assert [p.stock_index for p in chart.points] == [None, 100, 120, 130]
    assert [p.spy_index for p in chart.points] == [None, 100, None, 110]
    assert [p.excess_return_pp for p in chart.points] == [None, 0, None, 20]
    assert chart.points[1].drawdown_pct == -50
    assert price_history("TEST", "3mo", bars, []).warnings


def test_research_apis_normalize_live_shapes(
    runtime: AppRuntime, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = []

    class Quote:
        def __init__(self, symbol: str) -> None:
            self.symbol = symbol

        def history(self, *, period: str, auto_adjust: bool) -> pd.DataFrame:
            calls.append((self.symbol, period))
            if self.symbol == "SPY" and period == "3mo":
                raise ValueError("malformed response from upstream")
            if self.symbol == "OFF":
                raise OSError("offline")
            return pd.DataFrame(
                [{"Open": 10, "High": 10, "Low": 10, "Close": 10, "Adj Close": 9, "Volume": 10}],
                index=pd.to_datetime(["2026-01-02"]),
            )

        analyst_price_targets: ClassVar[dict[str, object]] = {
            "current": 20,
            "mean": 25,
            "low": float("nan"),
            "high": {"raw": 30},
        }
        earnings_estimate = pd.DataFrame(
            {"avg": [-0.25, 0.0], "numberOfAnalysts": [3, 4], "currency": ["USD", "USD"]},
            index=["0q", "+1q"],
        )

    monkeypatch.setattr("finlens.providers.market_data.yf.Ticker", Quote)
    runtime.market = YFinanceMarketProvider()
    with TestClient(create_app(runtime=runtime), base_url="http://localhost") as client:
        route = "/api/companies/BRK.B"
        assert client.get(route + "/prices?period=2y").json()["points"][0]["close"] == 9
        assert set(calls) == {("BRK-B", "2y"), ("SPY", "2y")}
        partial_chart = client.get(route + "/prices?period=3mo").json()
        assert partial_chart["warnings"] and partial_chart["points"][0]["spy_index"] is None
        assert partial_chart["points"][0]["close"] == 9
        assert client.get("/api/companies/OFF/prices").status_code == 503
        assert client.get(route + "/prices?period=invalid").status_code == 422
        result = client.get(route + "/consensus").json()
        assert result["price_targets"]["mean"] == 25 and result["price_targets"]["low"] is None
        assert [r["mean"] for r in result["eps_estimates"]] == [-0.25, 0]
        assert not result["warnings"]
        Quote.earnings_estimate = pd.DataFrame()
        partial = client.get("/api/companies/ACME/consensus").json()
        assert partial["warnings"] and partial["price_targets"]["high"] == 30
        assert not runtime.runs and not runtime.llm_client.call_records


def _base() -> dict[str, Any]:
    return dict(
        ticker="ACME",
        as_of_date="2026-01-01",
        base_fcf=100.0,
        wacc=0.1,
        fcf_growth_rate=0.1,
        projection_years=5,
        cash_and_equivalents=50.0,
        total_debt=20.0,
        diluted_shares=10.0,
        current_price=180.0,
    )


@pytest.mark.parametrize(
    "terminal",
    [
        {"terminal_growth_rate": 0.025},
        {"exit_metric": "ev_ebitda", "exit_multiple": 10.0, "terminal_ebitda": 200.0},
        {"exit_metric": "ev_fcf", "exit_multiple": 12.0},
    ],
)
def test_terminal_modes_reverse_and_scenarios(
    runtime: AppRuntime, terminal: dict[str, Any]
) -> None:
    base = {**_base(), **terminal}
    route = "/api/valuation/dcf"
    with TestClient(create_app(runtime=runtime), base_url="http://localhost") as client:
        res = client.post(route, json=base)
        assert res.status_code == 200
        direct = res.json()
        final_fcf = 100 * 1.1**5
        expected_tv = {
            "ev_fcf": 12 * final_fcf,
            "ev_ebitda": 2000.0,
            None: final_fcf * 1.025 / 0.075,
        }[terminal.get("exit_metric")]
        assert direct["terminal_value"] == pytest.approx(expected_tv, abs=0.005)
        spot = (500.0 + expected_tv / 1.1**5 + 30.0) / 10.0
        assert direct["implied_share_price"] == pytest.approx(spot, abs=0.005)
        grid = (
            direct["exit_sensitivity_grid"]
            if "exit_metric" in terminal
            else direct["sensitivity_grid"]
        )
        assert len(grid) == 25 and grid[12]["implied_share_price"] == direct["implied_share_price"]
        assert bool(direct["exit_sensitivity_grid"]) != bool(direct["sensitivity_grid"])
        reverse = client.post(
            route + "/reverse",
            json={**direct["inputs"], "current_price": spot, "fcf_growth_rate": 0.06},
        ).json()
        assert reverse["implied_growth_rate"] == pytest.approx(0.1, abs=1e-10)
        assert reverse["matched_price"] == pytest.approx(spot)
        assert reverse["warning"] is None
        outside = client.post(route + "/reverse", json={**base, "current_price": 1e8}).json()
        assert outside["implied_growth_rate"] is None and outside["warning"]
        scenarios = client.post(
            route + "/scenarios",
            json={
                "base": base,
                "bear": {"wacc": 0.12},
                "bull": {
                    "growth_stages": [
                        {"years": 2, "growth_rate": 0.2},
                        {"years": 3, "growth_rate": 0.1},
                    ]
                },
            },
        ).json()
        assert scenarios["base"] == direct
        assert scenarios["bull"]["projected_fcfs"] == [120.0, 144.0, 158.4, 174.24, 191.66]
        assert (
            scenarios["bear"]["implied_share_price"]
            < spot
            < scenarios["bull"]["implied_share_price"]
        )
        assert not runtime.llm_client.call_records


def test_forecast_contracts_reject_ambiguous_inputs(runtime: AppRuntime) -> None:
    route = "/api/valuation/dcf"
    base = {**_base(), "terminal_growth_rate": 0.025}
    with TestClient(create_app(runtime=runtime), base_url="http://localhost") as client:
        for name in ("total_debt", "cash_and_equivalents"):
            body = {k: v for k, v in base.items() if k != name}
            assert client.post(route, json=body).status_code == 422
        assert (
            client.post(
                route, json={**base, "total_debt": 0.0, "cash_and_equivalents": 0.0}
            ).status_code
            == 200
        )
        invalid_cases: list[dict[str, Any]] = [
            {"fcf_growth_rate": None, "growth_stages": [{"years": 1, "growth_rate": 0.1}]},
            {"growth_stages": [{"years": 5, "growth_rate": 0.1}]},
            {"exit_metric": "ev_fcf", "exit_multiple": 10},
            {
                "exit_metric": "ev_fcf",
                "exit_multiple": 10,
                "terminal_ebitda": 20,
                "terminal_growth_rate": None,
            },
            {"exit_metric": "ev_ebitda", "exit_multiple": 10, "terminal_growth_rate": None},
            {"terminal_growth_rate": None, "exit_multiple": 10},
            {"wacc": 0.025},
        ]
        for invalid in invalid_cases:
            assert client.post(route, json={**base, **invalid}).status_code == 422
        assert (
            client.post(route + "/reverse", json={**base, "current_price": None}).status_code == 422
        )
        comparison = {
            "base": base,
            "bear": {"exit_metric": "ev_fcf", "exit_multiple": 8},
            "bull": {"exit_metric": "ev_ebitda", "exit_multiple": 14, "terminal_ebitda": 210},
        }
        response = client.post(route + "/scenarios", json=comparison).json()
        assert response["bear"]["inputs"]["terminal_growth_rate"] is None
        assert response["bull"]["terminal_value"] == 2940
        assert (
            client.post(
                route + "/scenarios", json={**comparison, "bear": {"base_fcf": 2}}
            ).status_code
            == 422
        )
