"""Offline fault-injection unit tests for the pure Dual-Layer Verifier."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

import pytest

from finlens.domain.charts import statement_ledger, statement_rows
from finlens.domain.schemas import (
    AnnualFinancialStatement,
    CitationClaim,
    FilingChunk,
    MetricUnit,
    MetricValue,
    NumericClaim,
    Provenance,
    QuarterlyFinancialStatement,
    VerificationResult,
)
from finlens.domain.verifier import (
    ClaimAudit,
    audit_numeric_claims,
    check_draft,
    normalize_and_compare_metric,
    unread_numbers,
    verify_report_claims,
)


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
        # Within 1%, but not a rounding of 17.789: a figure of something else
        ("Revenue grew 17.70% year over year.", 1),
        ("Revenue grew 17.8% year over year.", 0),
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
        # A drawdown nearby says nothing about the direction of a return
        ("It returned 52.22% to the DCF value after a drawdown of 37.73%.", 1),
        ("The value grew 52.22% despite lower demand.", 1),  # a rise stated on the figure
        # unless the figure has a direction of its own
        ("It lost 52.22% with a drawdown of 37.73%.", 0),
        ("It was a negative 52.22% with a drawdown of 37.73%.", 0),
        ("It had a negative return of 52.22%, a maximum drawdown of 37.73%.", 0),
        ("The DCF implies a 52.22% shortfall to the current price.", 0),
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


@pytest.mark.unit
@pytest.mark.parametrize(
    ("prose", "unbacked"),
    [
        ("TTM free cash flow was an outflow of $46.89B.", 0),
        ("TTM free cash flow was -$46.89B.", 0),
        ("Free cash flow turned into a TTM deficit of $46.89B.", 0),
        ("TTM free cash flow was $46.89B.", 1),  # no word says it is negative
        ("TTM free cash flow was an inflow of $46.89B.", 1),
        ("TTM free cash flow was an outflow of $56.89B.", 1),  # wrong amount
    ],
)
def test_prose_states_a_negative_dollar_amount_as_an_outflow(prose: str, unbacked: int) -> None:
    result = verify_report_claims(
        numeric_claims=[],
        citation_claims=[],
        ground_truth_metrics=_computed_ledger(ttm_free_cash_flow_usd=(-46_892_000_000.0, "USD")),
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


@pytest.mark.unit
@pytest.mark.parametrize(
    ("prose", "unbacked"),
    [
        ("Revenue grew 17.79% year over year.", 0),
        ("Revenue fell 17.79% year over year.", 1),  # direction flipped in words
        ("Revenue declined by 17.79%.", 1),
        ("A decline of 17.79% in revenue.", 1),
        ("The DCF implies 52.22% downside to the current price.", 1),
        ("The DCF implies 52.22% upside to the current price.", 0),
        # A direction word near a figure it does not describe leaves the figure backed
        ("Revenue grew 17.79% YoY, while costs fell.", 0),
        ("Gross margin of 42.10%, down from the prior year.", 0),
        # A level or a spread is not a signed change: "lower" describes the comparison
        ("AMD's gross margin is 21.55% lower than NVDA's.", 0),
    ],
)
def test_prose_fall_is_not_backed_by_a_positive_change_metric(prose: str, unbacked: int) -> None:
    ledger = _computed_ledger(
        revenue_yoy_pct=(17.79, "pct"),
        dcf_upside_pct=(52.22, "pct"),
        gross_margin_pct=(42.10, "pct"),
        peer_spread_gross_margin_pp=(21.55, "pct"),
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
        # Scale written as bn / mn, a percentage spelled out, the multiplication sign as "x"
        ("Revenue was $215.9bn.", 0),
        ("Revenue was $315.9bn.", 1),
        ("Revenue was $215,938mn.", 0),
        ("Gross margin was 71.07 percent.", 0),
        ("Gross margin was 61.07 percent.", 1),
        ("P/E of 24.71\u00d7.", 0),
        ("P/E of 14.71\u00d7.", 1),
        # A percentage with a thousands separator is one figure, not "207.5%"
        ("Five-year growth of 1,207.5%.", 0),
        ("Five-year growth of 2,207.5%.", 1),
        # A filing may spell the percentage either way
        ("Data center revenue grew 12 percent.", 0),
        ("Data center revenue grew 12%.", 0),
        ("Data center revenue grew 13 percent.", 1),
        # "percent" only as a whole word after a number; 95 is the VaR confidence level
        ("The 95 percent VaR is a percentile; the percentage mix is unchanged.", 0),
    ],
)
def test_prose_figures_in_other_spellings_are_audited_like_the_usual_ones(
    prose: str, unbacked: int
) -> None:
    ledger = _computed_ledger(
        revenue_usd=(215.938e9, "USD"),
        gross_margin_pct=(71.07, "pct"),
        pe_ratio=(24.71, "multiple"),
        revenue_cagr_pct=(1207.5, "pct"),
    )
    filing = _filing_chunk(0, "Data center revenue grew 12 percent year over year.", "Item2")
    result = verify_report_claims(
        numeric_claims=[],
        citation_claims=[],
        ground_truth_metrics=ledger,
        retrieved_chunks=[filing],
        report_markdown=prose,
    )
    assert len(result.unverified_prose_numeric) == unbacked


@pytest.mark.unit
def test_empty_ledger_backs_no_prose_figure_and_a_missing_company_is_flagged_at_once() -> None:
    metrics, chunks = _ground_truth()
    invented = "ZZZZ revenue was $999.00B and gross margin was 99.5%."

    # No tool returned anything: the figures have nothing behind them
    no_evidence = verify_report_claims(
        numeric_claims=[],
        citation_claims=[],
        ground_truth_metrics={},
        retrieved_chunks=[],
        report_markdown=invented,
        required_tickers=["ZZZZ"],
    )
    assert no_evidence.status == "needs_revision"
    assert len(no_evidence.unverified_prose_numeric) == 2
    assert no_evidence.numeric_pass_rate == 0.0
    assert "No verified metrics for ZZZZ" in no_evidence.unverified_numeric[0]

    # One of two companies has no metrics: nothing to revise, so it is flagged on the first pass
    one_missing = verify_report_claims(
        numeric_claims=[],
        citation_claims=[],
        ground_truth_metrics=metrics,
        retrieved_chunks=chunks,
        report_markdown="NVDA gross margin was 71.07%.",
        revision_count=0,
        max_revisions=2,
        required_tickers=["NVDA", "ZZZZ"],
    )
    assert one_missing.status == "flagged"
    assert one_missing.unverified_prose_numeric == []
    assert one_missing.unverified_numeric == [
        "No verified metrics for ZZZZ: the data tools returned nothing, so no figure about it "
        "can be checked."
    ]
    assert "[EVIDENCE]" in one_missing.revision_feedback

    covered = verify_report_claims(
        numeric_claims=[],
        citation_claims=[],
        ground_truth_metrics=metrics,
        retrieved_chunks=chunks,
        report_markdown="NVDA gross margin was 71.07%.",
        required_tickers=["NVDA"],
    )
    assert covered.status == "verified"


def _claim(text: str, value: float, unit: MetricUnit, metric: str = "revenue_usd") -> NumericClaim:
    return NumericClaim(
        claim_text=text,
        metric_name=metric,
        reported_value=value,
        unit=unit,
        source_metric_id=f"AMD:{metric}",
    )


_COUNT_CHUNK = _filing_chunk(2, "At year end the Company operated 939 warehouses worldwide.")


@pytest.mark.unit
@pytest.mark.parametrize(
    ("claim", "bucket"),
    [
        (_claim("TTM revenue was $34.6B", 34.6, "USD_B"), "verified"),
        # The ledger's revenue is another period; the filing prints the figure stated
        (
            _claim("Nine-month operating cash flow was $168,300 million", 168_300.0, "USD_M"),
            "filing_backed",
        ),
        (_claim("Backlog reached $7.6 billion", 7.6, "USD_B", "backlog_usd"), "filing_backed"),
        # A count has no mark to be read by: its digits must be printed as written
        (_claim("Operated 939 warehouses", 939.0, "shares", "warehouse_count"), "filing_backed"),
        (_claim("TTM revenue was $99.9B", 99.9, "USD_B"), "contradicted"),
        (_claim("Operated 940 warehouses", 940.0, "shares", "warehouse_count"), "unsupported"),
        # The amounts are printed, the ratio worked out from them is not
        (
            _claim(
                "Coverage was 4.7x ($168,300 million / $35,525 million)",
                4.7,
                "multiple",
                "coverage",
            ),
            "unsupported",
        ),
        (_claim("Headcount grew sharply", 28_000.0, "shares", "headcount"), "unsupported"),
    ],
)
def test_claim_audit_sorts_a_claim_by_the_evidence_behind_it(
    claim: NumericClaim, bucket: str
) -> None:
    audit = audit_numeric_claims(
        numeric_claims=[claim, claim],  # a repeated claim counts once
        ground_truth_metrics=_computed_ledger(revenue_usd=(34_600_000_000.0, "USD")),
        retrieved_chunks=[*_STATEMENT_CHUNKS, _COUNT_CHUNK],
    )
    assert audit == ClaimAudit(**{**dict.fromkeys(ClaimAudit._fields, 0), bucket: 1})
    assert audit.total == 1
    assert audit.untraceable == (1 if bucket in {"contradicted", "unsupported"} else 0)


def _peer_findings(prose: str, chunks: Sequence[FilingChunk] = ()) -> VerificationResult:
    ledger = {
        f"{ticker}:beta": _computed_ledger(beta=(value, "pct"))["AMD:beta"]
        for ticker, value in (("AMD", 71.07), ("NVDA", 42.35))
    }
    return verify_report_claims(
        numeric_claims=[],
        citation_claims=[],
        ground_truth_metrics=ledger,
        retrieved_chunks=chunks,
        report_markdown=prose,
    )


@pytest.mark.unit
@pytest.mark.parametrize(
    ("prose", "unbacked"),
    [
        ("AMD's volatility versus SPY was 71.07%.", 0),
        ("AMD's volatility versus SPY was 42.35%.", 1),  # NVDA's
        ("AMD's volatility relative to the broader market was 42.35%.", 1),
        ("AMD's volatility was 71.07% versus 42.35%.", 0),  # the other company, unnamed
        ("AMD's volatility of 71.07% compares with the market leader's 42.35%.", 0),
        # The sentence is about its subject again once the other company has been named
        ("AMD outpaced NVDA, with a volatility of 71.07%.", 0),
        ("**AMD.** A volatility lead over NVDA, 71.07% in all.", 0),
        ("**AMD.** A volatility lead over NVDA of 42.35%.", 0),
        ("AMD's volatility was 42.35%, a lead over NVDA.", 1),
        # Written without spaces around the ticker and the figure
        ("AMD的波动率为71.07%。NVDA的波动率为42.35%。", 0),
        ("AMD的波动率为42.35%。NVDA的波动率为71.07%。", 2),
        ("AMD的波动率高达99.9%。", 1),
        ("AMD的营收为$47.94。利润率为9.99x。", 2),
    ],
)
def test_a_figure_belongs_to_the_company_its_words_name(prose: str, unbacked: int) -> None:
    assert len(_peer_findings(prose).unverified_prose_numeric) == unbacked


@pytest.mark.unit
@pytest.mark.parametrize(
    ("citation", "fabricated"),
    [
        ("[AMZN:10-Q:2026-10-30:Item1:000; AMZN:10-Q:2026-10-30:Item1:001]", 0),
        ("[AMZN:10-Q:2026-10-30:Item1:000, AMZN:10-Q:2026-10-30:Item9:001]", 1),
        ("(AMZN:10-K:2026-10-30:Item1:000)", 1),
        ("[amzn:10-k:2026-10-30:Item1:000]", 1),
        # Punctuation and Markdown around an id are no part of it
        ("**AMZN:10-Q:2026-10-30:Item1:000**: strong", 0),
        ("[`AMZN:10-Q:2026-10-30:Item1:000`]", 0),
        ("[AMZN:10-Q:2026-10-30:Item1:000, 001]", 1),  # cut short, so nobody can look it up
        ("[AMZN:10-Q:2026-10-30:Item1:000, Item9:001]", 1),
    ],
)
def test_every_chunk_id_in_the_prose_has_to_be_a_retrieved_one(
    citation: str, fabricated: int
) -> None:
    chunks = [_filing_chunk(0, "Sales rose."), _filing_chunk(1, "Costs fell.")]
    findings = _peer_findings(f"Demand is strong {citation}.", chunks)
    assert len(findings.unverified_citations) == fabricated


@pytest.mark.unit
def test_a_year_heading_a_table_backs_no_amount() -> None:
    chunk = _filing_chunk(0, "(In millions) 2026 2025 Net sales 1,871 1,655")
    result = verify_report_claims(
        numeric_claims=[],
        citation_claims=[],
        ground_truth_metrics={},
        retrieved_chunks=[chunk],
        report_markdown="Sales were $1.87 billion, not $2.03 billion.",
    )
    (finding,) = result.unverified_prose_numeric
    assert "$2.03 billion" in finding


@pytest.mark.unit
def test_claim_audit_has_only_the_ledger_when_no_filing_was_retrieved() -> None:
    claims = [
        _claim("TTM revenue was $34.6B", 34.6, "USD_B"),
        _claim("Backlog reached $7.6 billion", 7.6, "USD_B", "backlog_usd"),
    ]
    audit = audit_numeric_claims(
        numeric_claims=claims,
        ground_truth_metrics=_computed_ledger(revenue_usd=(34_600_000_000.0, "USD")),
        retrieved_chunks=[],
    )
    assert audit == ClaimAudit(verified=1, filing_backed=0, contradicted=0, unsupported=1)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("reported", "unit", "verified"),
    [
        (12.87, "multiple", True),  # "12.87x" is the same plain number as a ratio of 12.87
        (13.9, "multiple", False),  # an interchangeable unit does not excuse a wrong value
        (12.87, "pct", False),  # a percentage is not
    ],
)
def test_a_ratio_may_be_stated_as_a_multiple(
    reported: float, unit: MetricUnit, verified: bool
) -> None:
    result = normalize_and_compare_metric(
        reported_val=reported, reported_unit=unit, actual_val=12.87, actual_unit="ratio"
    )
    assert (result is not None and result[0]) is verified


@pytest.mark.unit
def test_feedback_on_an_unbacked_prose_figure_asks_to_delete_it() -> None:
    ledger = _computed_ledger(gross_margin_pct=(52.0, "pct"))

    def check(prose: str) -> str:
        return verify_report_claims(
            numeric_claims=[],
            citation_claims=[],
            ground_truth_metrics=ledger,
            retrieved_chunks=[],
            report_markdown=prose,
            revision_count=0,
            max_revisions=2,
        ).revision_feedback

    example = check("Gross margin is 52.00%. A $1,000,000 position would lose $12,000.")
    assert "$1,000,000" in example
    assert "delete it" in example
    assert "delete it" not in check("Gross margin is 52.00%.")


def _draft_ledger() -> dict[str, MetricValue]:
    return _computed_ledger(
        revenue_usd=(215.938e9, "USD"),
        gross_margin_pct=(71.07, "pct"),
        pe_ratio=(24.71, "multiple"),
        revenue_yoy_pct=(-5.2, "pct"),
        max_drawdown_pct=(-37.73, "pct"),
    )


@pytest.mark.unit
@pytest.mark.parametrize(
    ("prose", "unbacked"),
    [
        # Dollars named by a word instead of the sign
        ("Revenue was USD 215.94 billion.", 0),
        ("Revenue was USD 315.94 billion.", 1),
        ("Revenue was 215.94 billion dollars.", 0),
        ("Revenue was 315.94 billion US dollars.", 1),
        # A multiple written as "times"; a whole number only before what it is a multiple of
        ("It trades at 24.71 times earnings.", 0),
        ("It trades at 48.5 times.", 1),
        ("It trades at 48 times trailing earnings.", 1),
        ("It missed estimates 3 times.", 0),
        # Chinese prose: 亿 is 100 million
        ("营收为 2159.4 亿美元。", 0),
        ("营收为 3159 亿美元。", 1),
        ("营收为 $2159.4 亿。", 0),
        ("市盈率 24.71 倍。", 0),
        ("市盈率 48.5 倍。", 1),
        # A fall named in Chinese states the negative change; a rise does not
        ("毛利率 71.07%。营收同比下降 5.2%。", 0),
        ("营收同比下降了约 5.2%。", 0),
        ("营收同比增长 5.2%。", 1),
        ("最大回撤 37.73%。", 0),
        # A Chinese stop ends the sentence a direction word speaks for
        ("营收下降。毛利率 5.2%。", 1),
        (f"营收下降{chr(0xFF1B)}毛利率 5.2%。", 1),
    ],
)
def test_figures_spelled_in_words_or_in_chinese_are_audited(prose: str, unbacked: int) -> None:
    result = verify_report_claims(
        numeric_claims=[],
        citation_claims=[],
        ground_truth_metrics=_draft_ledger(),
        retrieved_chunks=[],
        report_markdown=prose,
    )
    assert len(result.unverified_prose_numeric) == unbacked


@pytest.mark.unit
@pytest.mark.parametrize(
    ("draft", "status", "checked"),
    [
        ("AMD 营收 2159.4 亿美元, 毛利率 71.07%, 市盈率 24.71 倍。", "backed", 3),
        ("AMD revenue was USD 315.94 billion at 24.71 times earnings.", "unbacked", 2),
        # No figure the check can read: never reported as backed
        ("AMD 的毛利率大约七成, beta 为 2.489。", "nothing_checked", 0),
        ("", "nothing_checked", 0),
    ],
)
def test_a_draft_is_backed_only_by_figures_the_check_could_read(
    draft: str, status: str, checked: int
) -> None:
    result = check_draft(
        draft=draft, tickers=["AMD"], ground_truth_metrics=_draft_ledger(), cited_chunks=[]
    )
    assert (result.status, result.figures_checked) == (status, checked)


@pytest.mark.unit
def test_a_draft_about_a_company_without_data_is_not_checked_at_all() -> None:
    result = check_draft(
        draft="XYZ revenue was $1.00B.", tickers=["XYZ"], ground_truth_metrics={}, cited_chunks=[]
    )
    assert result.status == "no_data"
    assert result.tickers_without_data == ["XYZ"]


@pytest.mark.unit
def test_a_draft_may_cite_only_excerpts_that_exist() -> None:
    chunk = _filing_chunk(0, "Data center revenue grew 12 percent year over year.", "Item2")
    ledger = _computed_ledger(gross_margin_pct=(52.0, "pct"))

    def check(draft: str) -> tuple[str, int, int]:
        result = check_draft(
            draft=draft, tickers=["AMD"], ground_truth_metrics=ledger, cited_chunks=[chunk]
        )
        return result.status, result.citations_checked, len(result.unbacked_citations)

    assert check(f"Data center revenue grew 12% [{chunk.chunk_id}].") == ("backed", 1, 0)
    assert check("Demand is strong [AMZN:10-Q:2026-10-30:Item2:007].") == ("unbacked", 1, 1)


@pytest.mark.unit
def test_numbers_the_check_passes_over_are_listed() -> None:
    draft = (
        "Revenue of 315.94 billion and 13,377 employees in FY2026, up from $1.2B at a P/E of "
        "24.71x and a beta of 2.489. 营收约 3159 亿, 占比六成, 即百分之六十。Filed on 2026-02-25 "
        "in its 10-K for Q4 with 3 segments."
    )
    assert unread_numbers(draft) == [
        "315.94 billion",
        "13,377",
        "2.489",
        "3159 亿",
        "六成",
        "百分之六十",
    ]


def _earlier_periods() -> dict[str, MetricValue]:
    return statement_ledger(
        statement_rows(
            [
                AnnualFinancialStatement(
                    ticker="AMD",
                    cik="0000002488",
                    filed_date=date(2025, 2, 5),
                    fiscal_year=2024,
                    period_end=date(2024, 12, 28),
                    revenue=60.92e9,
                    gross_profit=30.46e9,
                    diluted_shares=1.637e9,
                    source_tags={"revenue": "Revenues"},
                ),
                QuarterlyFinancialStatement(
                    ticker="AMD",
                    cik="0000002488",
                    filed_date=date(2027, 11, 3),
                    fiscal_year=2027,
                    fiscal_quarter="Q3",
                    period_end=date(2027, 9, 25),
                    revenue=115.84e9,
                ),
            ]
        )
    )


@pytest.mark.unit
def test_statement_history_becomes_one_dated_figure_per_amount_and_margin() -> None:
    dated = _earlier_periods()
    revenue = dated["AMD:revenue:FY2024"]
    assert (revenue.value, revenue.unit, revenue.period) == (60.92e9, "USD", "FY2024")
    assert (revenue.provenance.source, revenue.provenance.identifier) == ("sec_xbrl", "Revenues")
    margin = dated["AMD:gross_margin_pct:FY2024"]
    assert (margin.value, margin.unit, margin.provenance.source) == (50.0, "pct", "computed")
    assert dated["AMD:revenue:FY2027Q3"].period == "FY2027Q3"
    # A share count and a fiscal year are no figures a text states in dollars or percent
    assert not any("diluted_shares" in key or "fiscal_year" in key for key in dated)


_YEARS_ACROSS = "| Metric | {} | FY2026 |\n| :--- | ---: | ---: |\n| Revenue | $60.92B | $215.94B |"


@pytest.mark.unit
@pytest.mark.parametrize(
    ("draft", "unbacked"),
    [
        ("FY2024 revenue was $60.92B.", 0),
        ("Revenue was $60.92B in fiscal 2024, a gross margin of 50.00%.", 0),
        ("In FY24 revenue was $60.92B.", 0),
        ("2024 财年营收 $60.92B。", 0),
        # No period named, or another one: the figure is the latest year's or nothing
        ("Revenue was $60.92B.", 1),
        ("FY2025 revenue was $60.92B.", 1),
        ("FY2024 was a strong year. Revenue was $60.92B.", 1),
        # A quarter's figure needs its quarter named as well
        ("Q3 FY2027 revenue was $115.84B.", 0),
        ("FY2027Q3 revenue was $115.84B.", 0),
        ("Revenue in the third quarter of fiscal 2027 was $115.84B.", 0),
        ("2027 财年第三季度营收 $115.84B。", 0),
        ("FY2027 revenue was $115.84B.", 1),
        ("Q2 FY2027 revenue was $115.84B.", 1),
        # In a table the row or the header row names the period
        ("| FY2024 | $60.92B |", 0),
        (_YEARS_ACROSS.format("FY2024"), 0),
        (_YEARS_ACROSS.format("FY2023"), 1),
    ],
)
def test_a_figure_of_an_earlier_period_is_backed_only_where_that_period_is_named(
    draft: str, unbacked: int
) -> None:
    result = check_draft(
        draft=draft,
        tickers=["AMD"],
        ground_truth_metrics=_computed_ledger(revenue_usd=(215.938e9, "USD")),
        dated_figures=_earlier_periods(),
        cited_chunks=[],
    )
    assert len(result.unbacked_figures) == unbacked
