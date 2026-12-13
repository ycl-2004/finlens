"""Ticker canonicalization shared by every entry point, provider, and the RAG index key."""

from __future__ import annotations

from typing import Annotated

from pydantic import AfterValidator, StringConstraints


def canonical_ticker(ticker: str) -> str:
    """SEC/Yahoo share-class form: strip, upper-case, and map BRK.B to BRK-B."""
    return ticker.strip().upper().replace(".", "-")


Ticker = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=12,
        pattern=r"^[A-Za-z0-9]+(?:[.-][A-Za-z0-9]+)*$",
    ),
    AfterValidator(canonical_ticker),
]
