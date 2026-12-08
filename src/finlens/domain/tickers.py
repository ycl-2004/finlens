"""Ticker canonicalization shared by every entry point, provider, and the RAG index key."""

from __future__ import annotations


def canonical_ticker(ticker: str) -> str:
    """SEC/Yahoo share-class form: strip, upper-case, and map BRK.B to BRK-B."""
    return ticker.strip().upper().replace(".", "-")
