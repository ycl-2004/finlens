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
    assert evaluate_safe_expression("min(10, -5, 3) + abs(-7)", {}) == pytest.approx(2.0)
    assert evaluate_safe_expression("log(1) + 2 ** 3 + (-4) + (+6)", {}) == pytest.approx(10.0)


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
        "(-1) ** 0.5",
        "sqrt(-4)",
        "log(0)",
        "round(3.14, ndigits=1)",
        "abs()",
        "log(100, 10)",
        "abs(1, 2)",
        "round(1.5, 1, 2)",
        "1 / (1e308 * 10)",
        "True + 1",
        "'abc'",
        "10 // 2",
        "~1",
        "unknown_var + 1",
        "x = 1",
        "   ",
        "",
        "1 + " * 100 + "1",
    ],
)
def test_blocks_unsafe_or_invalid_expressions(malicious_expr: str) -> None:
    with pytest.raises(SafeExpressionError):
        evaluate_safe_expression(malicious_expr, {"x": 1.0})


@pytest.mark.unit
def test_rejects_non_finite_variable_or_overflow() -> None:
    with pytest.raises(SafeExpressionError):
        evaluate_safe_expression("x + 1", {"x": float("inf")})
    with pytest.raises(SafeExpressionError):
        evaluate_safe_expression("1e308 * 10", {})
