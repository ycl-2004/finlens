"""Small bulk files for exercising the same import path offline and in PostgreSQL."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from zipfile import ZipFile

import pytest


@pytest.fixture
def screening_files(tmp_path: Path) -> Path:
    listings = [
        (1045810, "NVDA", "NVIDIA CORP"),
        (1, "NV", "Example issuer"),
        (1, "NV-A", "Example issuer"),
        (2, "XYZ", "NV Holdings"),
        (3, "NVB", "Example foreign issuer"),
    ]
    directory = {
        str(i): {"cik_str": cik, "ticker": symbol, "title": name}
        for i, (cik, symbol, name) in enumerate(listings)
    }
    (tmp_path / "company_tickers.json").write_text(json.dumps(directory))
    with ZipFile(tmp_path / "companyfacts.zip", "w") as archive:
        archive.write(
            Path(__file__).parent / "fixtures" / "nvda_companyfacts_sample.json",
            "CIK0001045810.json",
        )
        archive.writestr("CIK0000000003.json", json.dumps({"facts": {"ifrs-full": {}}}))
    rows = [
        {
            "symbol": "NVDA",
            "sector": "Technology",
            "industry": "Semiconductors",
            "marketCap": "1000000000000.00",
        },
        {"symbol": "NV", "sector": "Finance", "industry": "Banks", "marketCap": "0.00"},
        {"symbol": "NV/A", "sector": "Finance", "industry": "Banks", "marketCap": "12345"},
        {
            "symbol": "NVB",
            "sector": "Technology",
            "industry": "Semiconductors",
            "marketCap": "3000000",
        },
    ]
    quotes = tmp_path / "nasdaq.json"
    quotes.write_text(json.dumps({"data": {"rows": rows}}))
    timestamp = datetime(2025, 3, 1, tzinfo=UTC).timestamp()
    os.utime(quotes, (timestamp, timestamp))
    return tmp_path
