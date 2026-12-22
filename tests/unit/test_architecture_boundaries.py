"""Enforce the import boundaries in docs/development.md, "Layout and dependency direction"."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

DOMAIN_DIR = Path(__file__).resolve().parents[2] / "src" / "finlens" / "domain"
PROVIDERS_DIR = Path(__file__).resolve().parents[2] / "src" / "finlens" / "providers"
STORAGE_DIR = Path(__file__).resolve().parents[2] / "src" / "finlens" / "storage"

FORBIDDEN_DOMAIN_IMPORT_PREFIXES = (
    "finlens.providers",
    "finlens.storage",
    "finlens.rag",
    "finlens.agents",
    "finlens.api",
    "finlens.cli",
    "httpx",
    "requests",
    "psycopg",
    "yfinance",
    "openai",
    "langchain",
    "langgraph",
)

FORBIDDEN_INFRA_IMPORT_PREFIXES = (
    "finlens.agents",
    "finlens.api",
    "finlens.cli",
)


def _extract_imported_modules(py_file: Path) -> set[str]:
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    return imported


@pytest.mark.unit
def test_domain_has_zero_io_or_llm_imports() -> None:
    """`domain/` must stay pure Python math/schemas with zero I/O, DB, or LLM dependencies."""
    domain_files = sorted(DOMAIN_DIR.glob("*.py"))
    assert domain_files, "Expected Python modules in src/finlens/domain/"

    violations: list[str] = []
    for py_file in domain_files:
        for mod in _extract_imported_modules(py_file):
            if any(
                mod == prefix or mod.startswith(f"{prefix}.")
                for prefix in FORBIDDEN_DOMAIN_IMPORT_PREFIXES
            ):
                violations.append(f"{py_file.name} imports forbidden module '{mod}'")

    assert not violations, "Domain boundary violations:\n" + "\n".join(violations)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("layer_name", "layer_dir"),
    [("providers", PROVIDERS_DIR), ("storage", STORAGE_DIR)],
)
def test_providers_and_storage_never_import_agents_api_or_cli(
    layer_name: str, layer_dir: Path
) -> None:
    """`providers/` and `storage/` may import `domain/` and `config.py`, never upper layers."""
    py_files = sorted(layer_dir.glob("*.py"))
    assert py_files, f"Expected Python modules in src/finlens/{layer_name}/"

    violations: list[str] = []
    for py_file in py_files:
        for mod in _extract_imported_modules(py_file):
            if any(
                mod == prefix or mod.startswith(f"{prefix}.")
                for prefix in FORBIDDEN_INFRA_IMPORT_PREFIXES
            ):
                violations.append(f"{layer_name}/{py_file.name} imports forbidden module '{mod}'")

    assert not violations, f"{layer_name} boundary violations:\n" + "\n".join(violations)
