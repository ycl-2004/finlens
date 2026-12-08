# ADR 001: Pure Deterministic Finance Domain Layer

## Context
LLMs routinely hallucinate arithmetic, misalign fiscal periods, or silently fabricate missing financial values when asked to compute ratios, DCF valuations, or risk statistics from raw text.

## Decision
Isolate all financial calculations (`ratios.py`, `valuation.py`, `risk.py`, `safe_expr.py`) inside `src/finlens/domain/` as pure Python functions over strict Pydantic v2 models (`ConfigDict(extra="forbid")`). Enforce zero imports from `providers/`, `storage/`, `agents/`, or any network/LLM SDK via an automated AST boundary test (`tests/unit/test_architecture_boundaries.py`).

## Consequences
- Every number carries explicit `Provenance` (`source`, `identifier`, `as_of_date`, `formula`).
- 100% of financial math is unit-testable offline at `$0` with deterministic assertions.
- Downstream LangGraph Verifier nodes can deterministically audit every claim in an LLM-written report against tool outputs.
