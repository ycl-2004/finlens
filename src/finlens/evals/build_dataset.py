"""Build the reproducible 100-question S&P 500 Golden Dataset & point-in-time Eval Snapshot."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

from finlens.config import get_settings
from finlens.domain.ratios import compute_financial_ratios, compute_ttm_and_quarterly_metrics
from finlens.domain.risk import compute_risk_metrics
from finlens.domain.schemas import (
    AnnualFinancialStatement,
    CompanyIdentity,
    FilingChunk,
    MarketSnapshot,
    MetricValue,
    PriceBar,
    QuarterlyFinancialStatement,
    RiskFreeRateQuote,
)
from finlens.domain.valuation import compute_valuation_multiples
from finlens.evals.schemas import EvalQuestion, ExpectedMetricTarget
from finlens.providers.fred import FredMacroProvider
from finlens.providers.market_data import YFinanceMarketProvider
from finlens.providers.sec_edgar import SecEdgarProvider
from finlens.providers.sec_filings import SecFilingTextProvider
from finlens.rag.chunker import chunk_filing_document

DEFAULT_EVAL_TICKERS: tuple[str, ...] = (
    "NVDA",
    "AMD",
    "AAPL",
    "MSFT",
    "GOOGL",
    "META",
    "AMZN",
    "AVGO",
    "COST",
    "WMT",
    "LLY",
    "JNJ",
    "V",
    "MA",
    "CRM",
)

# Committed eval inputs, relative to the repository root
EVAL_DATASET_PATH = Path("evals/dataset/sp500_golden_100.jsonl")
EVAL_SNAPSHOT_PATH = Path("evals/dataset/eval_snapshot_15.json")

PEER_PAIRS: tuple[tuple[str, str], ...] = (
    ("NVDA", "AMD"),
    ("AAPL", "MSFT"),
    ("GOOGL", "META"),
    ("COST", "WMT"),
    ("V", "MA"),
    ("LLY", "JNJ"),
    ("AMZN", "WMT"),
    ("NVDA", "AVGO"),
    ("MSFT", "CRM"),
    ("AAPL", "GOOGL"),
)


def _target(ticker: str, key: str, metrics: dict[str, MetricValue]) -> ExpectedMetricTarget | None:
    mv = metrics.get(f"{ticker}:{key}")
    if mv is None:
        return None
    return ExpectedMetricTarget(
        metric_key=f"{ticker}:{key}",
        expected_value=mv.value,
        unit=mv.unit,
        provenance_id=mv.provenance.identifier,
    )


def _extract_top_keywords(chunks: list[FilingChunk], *, limit: int = 3) -> list[str]:
    domain_terms = [
        "revenue",
        "margin",
        "supply chain",
        "competition",
        "regulatory",
        "export",
        "cloud",
        "ai",
        "cybersecurity",
        "inventory",
        "intellectual property",
        "international",
        "foreign exchange",
        "litigation",
        "customer concentration",
        "pricing",
        "research and development",
        "tariff",
    ]
    combined = " ".join(c.content.lower() for c in chunks[:15])
    found = [t for t in domain_terms if t in combined]
    return found[:limit] if found else ["risk", "revenue"]


def _template_turns(template_count: int, tickers: list[str]) -> Iterator[tuple[int, str]]:
    """Yield (template index, ticker) with the templates taking turns, each starting at an evenly
    spaced issuer, so a capped category asks every template and spreads over every issuer."""
    n = len(tickers)
    for turn in range(n):
        for idx in range(template_count):
            yield idx, tickers[(idx * n // template_count + turn) % n]


def generate_100_questions_from_snapshots(
    *,
    identities: dict[str, CompanyIdentity],
    all_metrics: dict[str, MetricValue],
    chunks_by_ticker: dict[str, list[FilingChunk]],
    snapshot_date: date,
) -> list[EvalQuestion]:
    """Deterministically generate exactly 100 grounded S&P 500 questions across 4 categories.

    Breakdown:
    - 40 fundamentals_ttm questions
    - 25 quant_risk questions
    - 20 peer_compare questions
    - 15 filing_rag questions
    """
    tickers = [t for t in DEFAULT_EVAL_TICKERS if t in identities]
    questions: list[EvalQuestion] = []
    q_num = 1

    # 1. 40 Fundamentals & TTM questions
    fund_templates: list[tuple[str, list[str]]] = [
        (
            "What were {name} ({t})'s latest fiscal year revenue and gross margin percentage?",
            ["revenue_usd", "gross_margin_pct"],
        ),
        (
            "What were {name} ({t})'s latest fiscal year free cash flow and FCF margin percentage?",
            ["free_cash_flow_usd", "fcf_margin_pct"],
        ),
        (
            "What were {name} ({t})'s latest fiscal year operating margin, net margin, and ROE?",
            ["operating_margin_pct", "net_margin_pct", "roe_pct"],
        ),
        (
            "What were {name} ({t})'s latest fiscal year YoY revenue growth and its P/E multiple "
            "on latest fiscal year net income?",
            ["revenue_yoy_pct", "pe_ratio"],
        ),
        (
            "What are {name} ({t})'s TTM revenue and TTM gross margin based on the last 4 quarters?",
            ["ttm_revenue_usd", "ttm_gross_margin_pct"],
        ),
        (
            "What are {name} ({t})'s latest single-quarter revenue and sequential QoQ revenue growth?",
            ["latest_quarter_revenue_usd", "revenue_qoq_pct"],
        ),
        (
            "What are {name} ({t})'s P/S and P/FCF multiples on latest fiscal year revenue and "
            "free cash flow?",
            ["ps_ratio", "p_fcf_ratio"],
        ),
        (
            "What were {name} ({t})'s latest fiscal year net income and debt-to-equity ratio?",
            ["net_income_usd", "debt_to_equity"],
        ),
    ]
    fund_count = 0
    for tmpl_idx, tk in _template_turns(len(fund_templates), tickers):
        if fund_count >= 40:
            break
        prompt_tmpl, keys = fund_templates[tmpl_idx]
        targets = [t for k in keys if (t := _target(tk, k, all_metrics)) is not None]
        if not targets:
            continue
        questions.append(
            EvalQuestion(
                question_id=f"Q{q_num:03d}",
                category="fundamentals_ttm",
                mode="single_stock",
                tickers=[tk],
                question=prompt_tmpl.format(name=identities[tk].company_name, t=tk),
                expected_metrics=targets,
                snapshot_date=snapshot_date,
            )
        )
        q_num += 1
        fund_count += 1

    # 2. 25 Quantitative Risk questions
    risk_templates: list[tuple[str, list[str]]] = [
        (
            "What are {name} ({t})'s 1-year annualized volatility and Beta versus SPY?",
            ["annualized_volatility_pct", "beta"],
        ),
        (
            "What are {name} ({t})'s 1-day 95% historical VaR and 1-year maximum drawdown?",
            ["var_95_historical_pct", "max_drawdown_pct"],
        ),
        (
            "What are {name} ({t})'s 1-year annualized return and Sharpe ratio using the 10Y Treasury rate?",
            ["annualized_return_pct", "sharpe_ratio"],
        ),
    ]
    risk_count = 0
    for tmpl_idx, tk in _template_turns(len(risk_templates), tickers):
        if risk_count >= 25:
            break
        prompt_tmpl, keys = risk_templates[tmpl_idx]
        targets = [t for k in keys if (t := _target(tk, k, all_metrics)) is not None]
        if not targets:
            continue
        questions.append(
            EvalQuestion(
                question_id=f"Q{q_num:03d}",
                category="quant_risk",
                mode="single_stock",
                tickers=[tk],
                question=prompt_tmpl.format(name=identities[tk].company_name, t=tk),
                expected_metrics=targets,
                snapshot_date=snapshot_date,
            )
        )
        q_num += 1
        risk_count += 1

    # 3. 20 Peer Comparison questions (2 angles per pair x 10 pairs = 20)
    peer_count = 0
    for t1, t2 in PEER_PAIRS:
        if t1 not in identities or t2 not in identities:
            continue
        pair_specs = [
            (
                f"Compare {t1} vs {t2} on latest fiscal year gross margin and free cash flow margin.",
                [
                    (t1, "gross_margin_pct"),
                    (t2, "gross_margin_pct"),
                    (t1, "fcf_margin_pct"),
                    (t2, "fcf_margin_pct"),
                ],
            ),
            (
                f"Compare {t1} vs {t2} on 1-year annualized volatility and Beta versus SPY.",
                [
                    (t1, "annualized_volatility_pct"),
                    (t2, "annualized_volatility_pct"),
                    (t1, "beta"),
                    (t2, "beta"),
                ],
            ),
        ]
        for q_text, tk_keys in pair_specs:
            if peer_count >= 20:
                break
            targets = [t for tk, k in tk_keys if (t := _target(tk, k, all_metrics)) is not None]
            if len(targets) < 2:
                continue
            questions.append(
                EvalQuestion(
                    question_id=f"Q{q_num:03d}",
                    category="peer_compare",
                    mode="peer_compare",
                    tickers=[t1, t2],
                    question=q_text,
                    expected_metrics=targets,
                    snapshot_date=snapshot_date,
                )
            )
            q_num += 1
            peer_count += 1

    # 4. 15 SEC Filing Qualitative / Risk RAG questions (1 per issuer)
    for tk in tickers[:15]:
        tk_chunks = chunks_by_ticker.get(tk, [])
        kws = _extract_top_keywords(tk_chunks, limit=3)
        sections = sorted({c.section for c in tk_chunks})[:3]
        questions.append(
            EvalQuestion(
                question_id=f"Q{q_num:03d}",
                category="filing_rag",
                mode="filing_diff",
                tickers=[tk],
                question=(
                    f"Based on {identities[tk].company_name} ({tk})'s latest SEC 10-K/10-Q filings, "
                    "summarize the primary risk factors and MD&A operating drivers with exact SEC chunk citations."
                ),
                expected_metrics=[],
                expected_sections=sections,
                expected_keywords=kws,
                snapshot_date=snapshot_date,
            )
        )
        q_num += 1

    return questions


def compute_snapshot_metrics(snapshot: dict[str, Any]) -> dict[str, MetricValue]:
    """Recompute every deterministic metric the golden dataset expects from a frozen snapshot."""
    rf = RiskFreeRateQuote.model_validate(snapshot["risk_free_rate"])
    spy_bars = [PriceBar.model_validate(b) for b in snapshot["spy_bars"]]
    all_metrics: dict[str, MetricValue] = {}
    for tk in snapshot["identities"]:
        annuals = [AnnualFinancialStatement.model_validate(s) for s in snapshot["annuals"][tk]]
        quarters = [QuarterlyFinancialStatement.model_validate(s) for s in snapshot["quarters"][tk]]
        snap = MarketSnapshot.model_validate(snapshot["market_snapshots"][tk])
        ttm = (
            compute_ttm_and_quarterly_metrics(
                quarters, latest_annual_end=annuals[-1].period_end if annuals else None
            )
            if quarters
            else None
        )
        if ttm is not None:
            for k, mv in ttm.metrics.items():
                all_metrics[f"{tk}:{k}"] = mv
        if annuals:
            ratios = compute_financial_ratios(annuals)
            multiples = compute_valuation_multiples(
                annuals[-1], snap, ttm=ttm, risk_free_rate=rf.rate
            )
            for k, mv in {**ratios.metrics, **multiples}.items():
                all_metrics[f"{tk}:{k}"] = mv
        if len(snap.bars) >= 3:
            risk = compute_risk_metrics(
                ticker=tk,
                bars=snap.bars,
                benchmark_bars=spy_bars,
                risk_free_rate=rf.rate,
            )
            for k, mv in risk.metrics.items():
                all_metrics[f"{tk}:{k}"] = mv
    return all_metrics


def questions_from_snapshot(snapshot: dict[str, Any]) -> list[EvalQuestion]:
    """Deterministically derive the 100 golden questions (with expected values) from a snapshot."""
    return generate_100_questions_from_snapshots(
        identities={
            k: CompanyIdentity.model_validate(v) for k, v in snapshot["identities"].items()
        },
        all_metrics=compute_snapshot_metrics(snapshot),
        chunks_by_ticker={
            k: [FilingChunk.model_validate(c) for c in v]
            for k, v in snapshot["filing_chunks"].items()
        },
        snapshot_date=date.fromisoformat(snapshot["snapshot_date"]),
    )


def write_dataset_from_snapshot(*, snapshot_path: Path, dataset_path: Path) -> list[EvalQuestion]:
    """Offline: rewrite the golden dataset from the frozen snapshot with the current engine."""
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    questions = questions_from_snapshot(snapshot)
    dataset_path.parent.mkdir(parents=True, exist_ok=True)
    with dataset_path.open("w", encoding="utf-8") as f:
        for q in questions:
            f.write(q.model_dump_json() + "\n")
    return questions


async def build_live_dataset_and_snapshot(
    *,
    dataset_path: Path,
    snapshot_path: Path,
    tickers: tuple[str, ...] = DEFAULT_EVAL_TICKERS,
) -> tuple[list[EvalQuestion], dict[str, Any]]:
    """Fetch live SEC XBRL + 10-K/10-Q + yfinance + FRED data for 15 S&P 500 issuers and freeze."""
    settings = get_settings()
    sec = SecEdgarProvider(
        user_agent=settings.sec_user_agent,
        rate_limit_rps=settings.sec_rate_limit_rps,
    )
    filings_provider = SecFilingTextProvider(
        user_agent=settings.sec_user_agent,
        rate_limit_rps=settings.sec_rate_limit_rps,
        sec_provider=sec,
    )
    market = YFinanceMarketProvider()
    fred = FredMacroProvider(api_key=settings.fred_api_key)

    rf: RiskFreeRateQuote = await fred.fetch_risk_free_rate()
    spy_bars: list[PriceBar] = await market.fetch_price_bars("SPY", period="1y")

    identities: dict[str, CompanyIdentity] = {}
    annuals_map: dict[str, list[AnnualFinancialStatement]] = {}
    quarters_map: dict[str, list[QuarterlyFinancialStatement]] = {}
    snapshots_map: dict[str, MarketSnapshot] = {}
    chunks_map: dict[str, list[FilingChunk]] = {}

    for tk in tickers:
        identity, annuals, quarters = await sec.fetch_all_statements(tk, years=5, quarters=8)
        snap = await market.fetch_market_snapshot(tk, period="1y")
        _, docs = await filings_provider.fetch_recent_filings(
            tk,
            forms=("10-K", "10-Q"),
            limit_per_form={"10-K": 1, "10-Q": 1},
        )
        chunks: list[FilingChunk] = []
        for doc in docs:
            chunks.extend(chunk_filing_document(doc, max_chunks_per_section=5))

        identities[tk] = identity
        annuals_map[tk] = annuals
        quarters_map[tk] = quarters
        snapshots_map[tk] = snap
        chunks_map[tk] = chunks[:30]

    bars = {"SPY": spy_bars, **{tk: snap.bars for tk, snap in snapshots_map.items()}}
    unpriced = [tk for tk, series in bars.items() if not series]
    if unpriced:  # Yahoo sometimes returns nothing; questions on risk would lose their answers
        raise RuntimeError(f"No price history for {', '.join(unpriced)}; kept the old snapshot.")

    frozen_snapshot: dict[str, Any] = {
        "snapshot_date": date.today().isoformat(),
        "risk_free_rate": rf.model_dump(mode="json"),
        "spy_bars": [b.model_dump(mode="json") for b in spy_bars],
        "identities": {k: v.model_dump(mode="json") for k, v in identities.items()},
        "annuals": {k: [s.model_dump(mode="json") for s in v] for k, v in annuals_map.items()},
        "quarters": {k: [s.model_dump(mode="json") for s in v] for k, v in quarters_map.items()},
        "market_snapshots": {k: v.model_dump(mode="json") for k, v in snapshots_map.items()},
        "filing_chunks": {k: [c.model_dump(mode="json") for c in v] for k, v in chunks_map.items()},
    }
    snapshot_path.parent.mkdir(parents=True, exist_ok=True)
    snapshot_path.write_text(json.dumps(frozen_snapshot, ensure_ascii=False), encoding="utf-8")
    questions = write_dataset_from_snapshot(snapshot_path=snapshot_path, dataset_path=dataset_path)
    return questions, frozen_snapshot


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[3]
    qs, _ = asyncio.run(
        build_live_dataset_and_snapshot(
            dataset_path=root / EVAL_DATASET_PATH,
            snapshot_path=root / EVAL_SNAPSHOT_PATH,
        )
    )
    print(f"Generated {len(qs)} grounded S&P 500 eval questions.")
