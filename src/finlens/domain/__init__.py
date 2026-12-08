"""Pure deterministic financial domain layer (zero I/O, zero LLM calls)."""

from finlens.domain.ratios import compute_financial_ratios, compute_ttm_and_quarterly_metrics
from finlens.domain.risk import compute_risk_metrics
from finlens.domain.safe_expr import SafeExpressionError, evaluate_safe_expression
from finlens.domain.schemas import (
    AnnualFinancialStatement,
    CitationClaim,
    CompanyIdentity,
    DCFInputs,
    DCFResult,
    DCFSensitivityCell,
    FilingChunk,
    LLMCallRecord,
    MarketSnapshot,
    MetricUnit,
    MetricValue,
    NumericClaim,
    PriceBar,
    Provenance,
    ProvenanceSource,
    QuarterlyFinancialStatement,
    RatioSummary,
    RiskFreeRateQuote,
    RiskMetrics,
    TTMSummary,
    VerificationResult,
)
from finlens.domain.valuation import compute_dcf_valuation, compute_valuation_multiples
from finlens.domain.verifier import verify_report_claims

__all__ = [
    "AnnualFinancialStatement",
    "CitationClaim",
    "CompanyIdentity",
    "DCFInputs",
    "DCFResult",
    "DCFSensitivityCell",
    "FilingChunk",
    "LLMCallRecord",
    "MarketSnapshot",
    "MetricUnit",
    "MetricValue",
    "NumericClaim",
    "PriceBar",
    "Provenance",
    "ProvenanceSource",
    "QuarterlyFinancialStatement",
    "RatioSummary",
    "RiskFreeRateQuote",
    "RiskMetrics",
    "SafeExpressionError",
    "TTMSummary",
    "VerificationResult",
    "compute_dcf_valuation",
    "compute_financial_ratios",
    "compute_risk_metrics",
    "compute_ttm_and_quarterly_metrics",
    "compute_valuation_multiples",
    "evaluate_safe_expression",
    "verify_report_claims",
]
