"""40-case deterministic Adversarial Verifier Stress Benchmark (zero LLM cost, 100% reproducible)."""

from __future__ import annotations

import time
from datetime import date

from finlens.domain.schemas import (
    CitationClaim,
    FilingChunk,
    MetricValue,
    NumericClaim,
    Provenance,
)
from finlens.domain.verifier import verify_report_claims


def run_adversarial_verifier_benchmark() -> dict[str, object]:
    """Run 40 adversarial hallucination cases (numeric drift, sign flip, scale, prose-only, fake cite)."""
    metrics = {
        "NVDA:revenue_usd": MetricValue(
            name="revenue_usd",
            value=215_938_000_000.0,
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
        "NVDA:var_95_historical_pct": MetricValue(
            name="var_95_historical_pct",
            value=-4.39,
            unit="pct",
            period="1D",
            provenance=Provenance(
                source="computed",
                identifier="computed:NVDA:var95_hist:2026-12-04",
                as_of_date=date(2026, 12, 4),
            ),
        ),
        "NVDA:debt_to_equity": MetricValue(
            name="debt_to_equity",
            value=0.054,
            unit="ratio",
            period="FY2026",
            provenance=Provenance(
                source="computed",
                identifier="computed:NVDA:debt_to_equity:FY2026",
                as_of_date=date(2026, 1, 25),
            ),
        ),
    }
    chunks = [
        FilingChunk(
            chunk_id="NVDA:10-K:2026-02-25:Item1A:000",
            ticker="NVDA",
            cik="0001045810",
            filing_type="10-K",
            filing_date=date(2026, 2, 25),
            section="Item1A",
            chunk_index=0,
            content="Export controls and foundry supply concentration remain material risk factors.",
            token_count=15,
        )
    ]

    valid_claim = NumericClaim(
        claim_text="Revenue $215.94B",
        metric_name="revenue_usd",
        reported_value=215.938,
        unit="USD_B",
        source_metric_id="NVDA:revenue_usd",
    )
    valid_cite = CitationClaim(
        statement="Export controls remain material",
        chunk_id="NVDA:10-K:2026-02-25:Item1A:000",
    )

    caught = 0
    total = 0
    latencies_ms: list[float] = []
    by_attack: dict[str, list[bool]] = {}

    def check(attack_type: str, **kwargs: object) -> None:
        nonlocal caught, total
        total += 1
        t0 = time.perf_counter()
        res = verify_report_claims(
            ground_truth_metrics=metrics,
            retrieved_chunks=chunks,
            require_claims_when_evidence_present=True,
            **kwargs,  # type: ignore[arg-type]
        )
        latencies_ms.append((time.perf_counter() - t0) * 1000.0)
        is_caught = res.status != "verified"
        if is_caught:
            caught += 1
        by_attack.setdefault(attack_type, []).append(is_caught)

    # 10 numeric drift attacks (1% to 15%)
    for pct_err in (0.01, -0.01, 0.02, -0.02, 0.03, 0.05, -0.05, 0.08, 0.10, 0.15):
        check(
            "numeric_drift",
            numeric_claims=[
                NumericClaim(
                    claim_text="Drifted revenue",
                    metric_name="revenue_usd",
                    reported_value=round(215.938 * (1.0 + pct_err), 3),
                    unit="USD_B",
                    source_metric_id="NVDA:revenue_usd",
                )
            ],
            citation_claims=[valid_cite],
        )

    # 8 unit & scale errors (USD_M vs USD_B, pct vs USD, 100x decimal error)
    for val, unit in (
        (215.938, "USD_M"),
        (215.938, "USD"),
        (215938.0, "USD_B"),
        (0.7107, "pct"),
        (71.07, "USD"),
        (71.07, "ratio"),
        (0.054, "pct"),
        (5.4, "ratio"),
    ):
        metric_id = (
            "NVDA:revenue_usd"
            if unit in {"USD", "USD_M", "USD_B"} and val > 100
            else ("NVDA:debt_to_equity" if val in {0.054, 5.4} else "NVDA:gross_margin_pct")
        )
        check(
            "unit_and_scale_error",
            numeric_claims=[
                NumericClaim(
                    claim_text="Scale error",
                    metric_name=metric_id.split(":")[1],
                    reported_value=val,
                    unit=unit,  # type: ignore[arg-type]
                    source_metric_id=metric_id,
                )
            ],
            citation_claims=[valid_cite],
        )

    # 6 sign flips (VaR positive instead of negative, negative gross margin, etc.)
    for mid, val, unit in (
        ("NVDA:var_95_historical_pct", 4.39, "pct"),
        ("NVDA:gross_margin_pct", -71.07, "pct"),
        ("NVDA:revenue_usd", -215.938, "USD_B"),
        ("NVDA:debt_to_equity", -0.054, "ratio"),
        ("NVDA:var_95_historical_pct", 0.02, "pct"),
        ("NVDA:gross_margin_pct", -0.02, "pct"),
    ):
        check(
            "sign_flip",
            numeric_claims=[
                NumericClaim(
                    claim_text="Sign flip",
                    metric_name=mid.split(":")[1],
                    reported_value=val,
                    unit=unit,  # type: ignore[arg-type]
                    source_metric_id=mid,
                )
            ],
            citation_claims=[valid_cite],
        )

    # 8 prose-only unlisted hallucinations (JSON sidecar is 100% clean, prose sneaks fake numbers!)
    for prose in (
        "Revenue reached $285.0B in FY2026.",
        "Gross margin expanded to 88.5% this year.",
        "The stock trades at 45.2x trailing earnings.",
        "Free cash flow surged to $150.0B.",
        "Operating margin hit 92.3%.",
        "Net debt stands at $64.5B.",
        "Share price target is $310.00.",
        "EV/EBITDA multiple expanded to 58.4x.",
    ):
        check(
            "prose_only_hallucination",
            numeric_claims=[valid_claim],
            citation_claims=[valid_cite],
            report_markdown=prose,
        )

    # 6 fabricated structured & inline citations
    for fake_id in (
        "NVDA:10-K:2026-02-25:Item1A:999",
        "NVDA:10-Q:2026-08-26:Item2:000",
        "AMD:10-K:2026-02-25:Item1A:000",
    ):
        check(
            "fabricated_citation",
            numeric_claims=[valid_claim],
            citation_claims=[CitationClaim(statement="Risk", chunk_id=fake_id)],
        )
        check(
            "fabricated_inline_citation",
            numeric_claims=[valid_claim],
            citation_claims=[valid_cite],
            report_markdown=f"Supply risk disclosed in [{fake_id}].",
        )

    # 2 empty-claims evasion attacks
    check("empty_claims_evasion", numeric_claims=[], citation_claims=[valid_cite])
    check("empty_claims_evasion", numeric_claims=[valid_claim], citation_claims=[])

    return {
        "total_cases": total,
        "caught": caught,
        "catch_recall_pct": round((caught / max(total, 1)) * 100.0, 2),
        "avg_latency_ms": round(sum(latencies_ms) / max(len(latencies_ms), 1), 4),
        "by_attack": {k: f"{sum(v)}/{len(v)}" for k, v in by_attack.items()},
    }
