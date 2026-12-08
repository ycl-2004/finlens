"""Offline security & correctness tests for the AST-whitelisted expression evaluator."""

from __future__ import annotations

import pytest

from finlens.domain.safe_expr import SafeExpressionError, evaluate_safe_expression


@pytest.mark.unit
def test_valid_financial_expressions() -> None:
    variables = {"fcf": 60_853.0, "rev": 130_497.0, "debt": 8_463.0, "cash": 8_589.0}
    assert evaluate_safe_expression("(fcf / rev) * 100", variables) == pytest.approx(
        46.631723, rel=1e-5
    )
    assert evaluate_safe_expression("max(debt - cash, 0)", variables) == pytest.approx(0.0)
    assert evaluate_safe_expression("sqrt(16) + round(3.14159, 2)", {}) == pytest.approx(7.14)


@pytest.mark.unit
@pytest.mark.parametrize(
    "malicious_expr",
    [
        "__import__('os').system('echo pwned')",
        "(1).__class__.__mro__",
        "open('/etc/passwd').read()",
        "lambda x: x + 1",
        "[x for x in range(10)]",
        "10 / 0",
        "2 ** 1000",
        "unknown_var + 1",
        "",
    ],
)
def test_blocks_unsafe_or_invalid_expressions(malicious_expr: str) -> None:
    with pytest.raises(SafeExpressionError):
        evaluate_safe_expression(malicious_expr, {"x": 1.0})
