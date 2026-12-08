"""Offline fault-injection unit tests for the pure Dual-Layer Verifier."""

from __future__ import annotations

from datetime import date

import pytest

from finlens.domain.schemas import (
    CitationClaim,
    FilingChunk,
    MetricUnit,
    MetricValue,
    NumericClaim,
    Provenance,
)
from finlens.domain.verifier import verify_report_claims


def _ground_truth() -> tuple[dict[str, MetricValue], list[FilingChunk]]:
    metrics = {
        "NVDA:revenue_usd": MetricValue(
            name="revenue_usd",
            value=215_940_000_000.0,
            unit="USD",
            period="FY2026",
            provenance=Provenance(
                source="sec_xbrl",
                identifier="CIK0001045810:Revenues:FY2026",
                as_of_date=date(2026, 1, 25),
            ),
        ),
        "NVDA:gross_margin_pct": MetricValue(
            name="gross_margin_pct",
            value=71.07,
            unit="pct",
            period="FY2026",
            provenance=Provenance(
                source="computed",
                identifier="computed:NVDA:gross_margin_pct:FY2026",
                as_of_date=date(2026, 1, 25),
            ),
        ),
    }
    chunks = [
        FilingChunk(
            chunk_id="NVDA:10-K:2026-02-26:Item1A:000",
            ticker="NVDA",
            cik="0001045810",
            filing_type="10-K",
            filing_date=date(2026, 2, 26),
            section="Item1A",
            chunk_index=0,
            content="Export control risk factors.",
            token_count=10,
        )
    ]
    return metrics, chunks


@pytest.mark.unit
def test_verifier_passes_with_usd_billion_scaling_and_valid_citations() -> None:
    metrics, chunks = _ground_truth()
    res = verify_report_claims(
        numeric_claims=[
            NumericClaim(
                claim_text="FY2026 revenue reached $215.94B",
                metric_name="revenue_usd",
                reported_value=215.94,
                unit="USD_B",
                source_metric_id="NVDA:revenue_usd",
            ),
            NumericClaim(
                claim_text="Gross margin was 71.1%",
                metric_name="gross_margin_pct",
                reported_value=71.1,
                unit="pct",
                source_metric_id="NVDA:gross_margin_pct",
            ),
        ],
        citation_claims=[
            CitationClaim(
                statement="Export controls remain a material risk.",
                chunk_id="NVDA:10-K:2026-02-26:Item1A:000",
            )
        ],
        ground_truth_metrics=metrics,
        retrieved_chunks=chunks,
    )
    assert res.status == "verified"
    assert res.numeric_pass_rate == 1.0
    assert res.citation_pass_rate == 1.0


@pytest.mark.unit
def test_verifier_catches_5pct_hallucination_and_fabricated_citation_then_flags() -> None:
    metrics, chunks = _ground_truth()
    bad_numeric = [
        NumericClaim(
            claim_text="FY2026 revenue was $226.74B",  # +5% hallucinated error
            metric_name="revenue_usd",
            reported_value=226.74,
            unit="USD_B",
            source_metric_id="NVDA:revenue_usd",
        )
    ]
    bad_cites = [
        CitationClaim(
            statement="Invented risk claim",
            chunk_id="NVDA:10-K:2026-02-26:Item1A:999",
        )
    ]

    # Attempt 0 (< max_revisions=2) -> needs_revision with exact diff feedback
    res_retry = verify_report_claims(
        numeric_claims=bad_numeric,
        citation_claims=bad_cites,
        ground_truth_metrics=metrics,
        retrieved_chunks=chunks,
        revision_count=0,
        max_revisions=2,
    )
    assert res_retry.status == "needs_revision"
    assert len(res_retry.unverified_numeric) == 1
    assert len(res_retry.unverified_citations) == 1
    assert "NVDA:10-K:2026-02-26:Item1A:000" in res_retry.revision_feedback

    # Attempt 2 (== max_revisions=2) -> flagged (never silently passes!)
    res_flagged = verify_report_claims(
        numeric_claims=bad_numeric,
        citation_claims=bad_cites,
        ground_truth_metrics=metrics,
        retrieved_chunks=chunks,
        revision_count=2,
        max_revisions=2,
    )
    assert res_flagged.status == "flagged"
    assert res_flagged.numeric_pass_rate == 0.0
    assert res_flagged.citation_pass_rate == 0.0


@pytest.mark.unit
def test_prose_figure_keeps_decimals_after_thousands_separator() -> None:
    from finlens.domain.verifier import _extract_prose_financial_figures

    figures = _extract_prose_financial_figures("revenue of $1,234.5 million and $2,150.75 cash")
    assert [(f.snippet, f.value, f.unit, f.number, f.scale) for f in figures] == [
        ("$1,234.5 million", 1_234_500_000.0, "USD", "1,234.5", "million"),
        ("$2,150.75", 2150.75, "USD", "2,150.75", None),
    ]


@pytest.mark.unit
def test_prose_signs_ranges_and_product_names() -> None:
    from finlens.domain.verifier import _extract_prose_financial_figures

    text = (
        "Guidance implies 2%\u20133% growth and $16\u2013$18 billion capex; drawdown of "
        "\u201312.71%, VaR \u22122.01%, net debt/EBITDA -1.13x, net cash -$16.3B, on MI350X GPUs."
    )
    assert [(f.snippet, f.value) for f in _extract_prose_financial_figures(text)] == [
        ("2%", 2.0),
        ("3%", 3.0),
        ("$16", 16.0),
        ("$18 billion", 18_000_000_000.0),
        ("\u201312.71%", -12.71),
        ("\u22122.01%", -2.01),
        ("-1.13x", -1.13),
        ("-$16.3B", -16_300_000_000.0),
    ]


def _computed_ledger(**metrics: tuple[float, MetricUnit]) -> dict[str, MetricValue]:
    return {
        f"AMD:{name}": MetricValue(
            name=name,
            value=value,
            unit=unit,
            period="1Y",
            provenance=Provenance(
                source="computed", identifier=f"AMD:{name}", as_of_date=date(2026, 12, 4)
            ),
        )
        for name, (value, unit) in metrics.items()
    }


def _negative_risk_ledger() -> dict[str, MetricValue]:
    return _computed_ledger(dcf_upside_pct=(-52.22, "pct"), max_drawdown_pct=(-37.73, "pct"))


@pytest.mark.unit
@pytest.mark.parametrize(
    ("prose", "unbacked"),
    [
        ("Net debt/EBITDA is 0.24x.", 0),  # 0.2438 at two decimals
        ("Revenue grew 18% year over year.", 0),  # 17.789 at zero decimals
        ("Net debt/EBITDA is 0.25x.", 1),
        ("Revenue grew 17% year over year.", 1),
        ("Leverage is about 1x.", 1),  # one significant digit identifies nothing
        ("Shortfall was -6%.", 1),  # one significant digit (CVaR is -5.8)
    ],
)
def test_prose_display_rounding_matches_ledger_to_the_last_printed_digit(
    prose: str, unbacked: int
) -> None:
    ledger = _computed_ledger(
        net_debt_to_ebitda=(0.2438, "ratio"),
        revenue_yoy_pct=(17.789, "pct"),
        beta=(0.918, "ratio"),
        cvar_95_pct=(-5.8, "pct"),
    )
    result = verify_report_claims(
        numeric_claims=[],
        citation_claims=[],
        ground_truth_metrics=ledger,
        retrieved_chunks=[],
        report_markdown=prose,
    )
    assert len(result.unverified_prose_numeric) == unbacked


@pytest.mark.unit
@pytest.mark.parametrize(
    ("prose", "unbacked"),
    [
        ("The DCF value sits 52.22% below the current price.", 0),
        ("That is an 52.22% downside to spot.", 0),
        ("A maximum drawdown of 37.73% over the trailing year.", 0),
        ("A maximum drawdown of \u201337.73% over the trailing year.", 0),
        ("The DCF implies 52.22% upside.", 1),  # sign flipped in words
        ("Upside of 52.22% to the DCF value.", 1),  # sign flipped in words
        ("Shares are 52.22% above the DCF value.", 1),
        ("Revenue grew 52.22% this year.", 1),  # no decline cue: magnitude alone is not enough
        ("The largest peak-to-trough decline over the trailing year was about 37.73%.", 0),
        ("On its worst days the stock lost at least 37.73%.", 0),
        ("A drawdown of 37.73%.\n\n**Upside considerations:** none.", 0),  # next sentence
        ("Shares fell hard this year. The DCF implies 52.22% upside.", 1),  # previous sentence
    ],
)
def test_prose_states_negative_metrics_as_magnitude_with_a_decline_word(
    prose: str, unbacked: int
) -> None:
    result = verify_report_claims(
        numeric_claims=[],
        citation_claims=[],
        ground_truth_metrics=_negative_risk_ledger(),
        retrieved_chunks=[],
        report_markdown=prose,
    )
    assert len(result.unverified_prose_numeric) == unbacked


def _filing_chunk(index: int, content: str, section: str = "Item1") -> FilingChunk:
    return FilingChunk(
        chunk_id=f"AMZN:10-Q:2026-10-30:{section}:{index:03d}",
        ticker="AMZN",
        cik="0001018724",
        filing_type="10-Q",
        filing_date=date(2026, 10, 30),
        section=section,
        chunk_index=index,
        content=content,
        token_count=len(content.split()),
    )


_STATEMENT_CHUNKS = [
    _filing_chunk(
        0,
        "CONSOLIDATED STATEMENTS OF CASH FLOWS (in millions) Net cash provided by (used in) "
        "operating activities 35,525 42,422 130,691 168,300 INVESTING ACTIVITIES",
    ),
    # Continuation of the same table: no unit declaration of its own
    _filing_chunk(1, "Net cash used in investing activities ( 95,300 ) ( 304,344 ) FINANCING"),
    _filing_chunk(
        0,
        "Operating income for the quarter was $2.8 billion compared to $1.3 billion a year ago. "
        "Diluted earnings per share were $ 1.95, and gross margin was 48.2%. "
        "Backlog reached $7.6B.",
        section="Item2",
    ),
]


@pytest.mark.unit
@pytest.mark.parametrize(
    "prose",
    [
        "Operating cash flow reached $168,300 million.",  # same chunk declares (in millions)
        "Investing outflows were $304,344 million.",  # header sits in the previous chunk
        "Operating income rose to $2.8B from $1.3B.",  # scale word printed in the filing
        "Diluted EPS was $1.95 and gross margin 48.2%.",  # unscaled dollars and a percentage
        "Backlog stood at $7.6 billion.",  # filing abbreviates the scale as B
        "Investing outflows were $304.344B.",  # 304,344 millions restated in billions
        "Investing outflows were $304.3B.",  # same, rounded to the last printed digit
    ],
)
def test_prose_figures_printed_in_retrieved_filings_are_backed(prose: str) -> None:
    metrics, _ = _ground_truth()
    result = verify_report_claims(
        numeric_claims=[],
        citation_claims=[],
        ground_truth_metrics=metrics,
        retrieved_chunks=_STATEMENT_CHUNKS,
        report_markdown=prose,
    )
    assert result.unverified_prose_numeric == []


@pytest.mark.unit
@pytest.mark.parametrize(
    "prose",
    [
        "Investing outflows were $304,344 billion.",  # filing number, wrong scale
        "Operating cash flow reached $168,300 thousand.",  # filing number, wrong scale
        "Operating income rose to $1.3M.",  # printed as $1.3 billion
        "Backlog stood at $7.6M.",  # printed as $7.6B
        "Operating income was $1.3.",  # number printed with a scale, prose drops it
        "Investing outflows were $304.4B.",  # off by more than the last printed digit
        "Investing outflows were $300B.",  # three digits, still off
        "Operating income was $168,300.",  # unscaled, but the filing never prints it as dollars
        "Operating income rose to $3.1B.",  # number absent from the filing
        "Gross margin was 48.5%.",  # percentage absent from the filing
    ],
)
def test_prose_figures_not_printed_at_that_scale_stay_unbacked(prose: str) -> None:
    metrics, _ = _ground_truth()
    result = verify_report_claims(
        numeric_claims=[],
        citation_claims=[],
        ground_truth_metrics=metrics,
        retrieved_chunks=_STATEMENT_CHUNKS,
        report_markdown=prose,
    )
    assert len(result.unverified_prose_numeric) == 1


@pytest.mark.unit
def test_adversarial_verifier_40_cases_100pct_catch() -> None:
    from finlens.evals.adversarial_verifier import run_adversarial_verifier_benchmark

    summary = run_adversarial_verifier_benchmark()
    assert summary["total_cases"] == 40
    assert summary["caught"] == 40
    assert summary["catch_recall_pct"] == 100.0
