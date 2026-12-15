"""AST-whitelisted arithmetic evaluator for safe ad-hoc financial ratio calculations."""

from __future__ import annotations

import ast
import math
import operator
from collections.abc import Callable, Mapping

MAX_EXPRESSION_LENGTH = 256
MAX_EXPONENT = 100.0

_BIN_OPS: dict[type[ast.operator], Callable[[float, float], float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}

_UNARY_OPS: dict[type[ast.unaryop], Callable[[float], float]] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

_SAFE_FUNCS: dict[str, Callable[..., float]] = {
    "abs": lambda x: float(abs(x)),
    "min": lambda *xs: float(min(xs)),
    "max": lambda *xs: float(max(xs)),
    "round": lambda x, n=0: float(round(x, int(n))),
    "sqrt": lambda x: float(math.sqrt(x)),
    "log": lambda x: float(math.log(x)),
}


class SafeExpressionError(ValueError):
    """Raised when an expression violates the safe arithmetic AST whitelist."""


def _eval_node(node: ast.AST, variables: Mapping[str, float]) -> float:
    """Evaluate one node; an infinite or NaN intermediate (1e308 * 10) never reaches its parent."""
    value = _eval_unchecked(node, variables)
    if not math.isfinite(value):
        raise SafeExpressionError("Expression evaluated to a non-finite value.")
    return value


def _eval_unchecked(node: ast.AST, variables: Mapping[str, float]) -> float:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, variables)

    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, int | float):
            raise SafeExpressionError(f"Unsupported constant type: {type(node.value).__name__}")
        return float(node.value)

    if isinstance(node, ast.Name):
        if node.id not in variables:
            raise SafeExpressionError(f"Unknown variable: {node.id}")
        return float(variables[node.id])

    if isinstance(node, ast.UnaryOp):
        op_fn = _UNARY_OPS.get(type(node.op))
        if op_fn is None:
            raise SafeExpressionError(f"Unsupported unary operator: {type(node.op).__name__}")
        return op_fn(_eval_node(node.operand, variables))

    if isinstance(node, ast.BinOp):
        left = _eval_node(node.left, variables)
        right = _eval_node(node.right, variables)
        if isinstance(node.op, ast.Pow):
            if abs(right) > MAX_EXPONENT:
                raise SafeExpressionError(f"Exponent exceeds safety bound ({MAX_EXPONENT}).")
            try:
                pow_val = left**right
                if isinstance(pow_val, complex):
                    raise SafeExpressionError("Complex number result is not permitted.")
                return float(pow_val)
            except (OverflowError, ZeroDivisionError, ValueError, TypeError) as exc:
                raise SafeExpressionError(str(exc)) from exc
        bin_fn = _BIN_OPS.get(type(node.op))
        if bin_fn is None:
            raise SafeExpressionError(f"Unsupported binary operator: {type(node.op).__name__}")
        if isinstance(node.op, ast.Div) and right == 0.0:
            raise SafeExpressionError("Division by zero.")
        return float(bin_fn(left, right))

    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in _SAFE_FUNCS:
            raise SafeExpressionError("Only whitelisted math functions are permitted.")
        if node.keywords:
            raise SafeExpressionError("Keyword arguments are not permitted.")
        args = [_eval_node(arg, variables) for arg in node.args]
        if not args:
            raise SafeExpressionError(f"Function '{node.func.id}' requires at least one argument.")
        try:
            return _SAFE_FUNCS[node.func.id](*args)
        except (ValueError, ZeroDivisionError, OverflowError, TypeError) as exc:
            # TypeError: wrong argument count, e.g. log(100, 10)
            raise SafeExpressionError(str(exc)) from exc

    raise SafeExpressionError(f"Disallowed AST construct: {type(node).__name__}")


def evaluate_safe_expression(expression: str, variables: Mapping[str, float]) -> float:
    """Safely evaluate an arithmetic expression over named numeric variables.

    Rejects attribute access, imports, subscripts, lambdas, comprehensions, and non-whitelisted calls.
    """
    cleaned = expression.strip()
    if not cleaned:
        raise SafeExpressionError("Expression cannot be empty.")
    if len(cleaned) > MAX_EXPRESSION_LENGTH:
        raise SafeExpressionError(f"Expression exceeds max length ({MAX_EXPRESSION_LENGTH}).")

    try:
        tree = ast.parse(cleaned, mode="eval")
    except SyntaxError as exc:
        raise SafeExpressionError(f"Invalid expression syntax: {exc.msg}") from exc

    return _eval_node(tree, variables)
