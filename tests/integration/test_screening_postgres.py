"""Bulk import through the CLI followed by real PostgreSQL search and history queries."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from zipfile import ZipFile

import psycopg
import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from finlens.api.app import create_app
from finlens.api.deps import build_runtime
from finlens.cli import main
from finlens.config import Settings
from finlens.providers.screening import iter_companies
from finlens.storage.company_repo import CompanyRepository
from finlens.storage.db import DatabaseManager
from finlens.storage.run_repo import AnalysisRunRepository

pytestmark = pytest.mark.integration


def test_import_search_categories_and_transactional_refresh(
    pg_db: DatabaseManager,
    pg_test_database_url: str,
    screening_files: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(DATABASE_URL=pg_test_database_url)
    client = TestClient(
        create_app(runtime=build_runtime(settings=settings)), base_url="http://localhost"
    )
    assert client.get("/api/companies").status_code == 503
    monkeypatch.setattr(main, "get_settings", lambda: settings)
    result = CliRunner().invoke(
        main.app, ["refresh-companies", "--source-dir", str(screening_files)]
    )
    assert result.exit_code == 0, result.exception
    assert "4 companies and 5 tickers" in result.output

    page = client.get("/api/companies?q=nv").json()
    assert page["total"] == 4
    assert [r["ticker"] for r in page["items"]] == ["NV", "NVDA", "NVB", "XYZ"]
    assert page["items"][-1]["matched_ticker"] is None
    assert client.get("/api/companies?q=%25").json()["total"] == 0
    alias = client.get("/api/companies?q=nv.a").json()["items"][0]
    assert alias["matched_ticker"] == "NV-A" and alias["ticker"] == "NV"
    assert client.get("/api/companies/nv.a").json()["matched_ticker"] == "NV-A"
    assert client.get("/api/companies/INVALID").status_code == 404
    assert client.get("/api/companies/NV").json()["warnings"]
    assert client.get("/api/companies/nvda").json()["metric_details"]["pe_ratio"]["value"] == 13.72

    categories = client.get("/api/companies/categories").json()
    assert categories["as_of_date"] == "2025-03-01"
    assert categories["total"] == 4 and categories["ticker_count"] == 5
    assert categories["coverage"] == {"full": 1, "partial": 0, "stale": 0, "none": 3}
    assert categories["sectors"] == {"Technology": 2, "Finance": 1, "Unclassified": 1}
    assert categories["metric_counts"]["market_cap_usd"] == 2
    assert categories["metric_counts"]["pe_ratio"] == 1
    assert categories["metric_units"]["gross_margin_pct"] == "pct"
    assert client.get("/api/companies?industry=Unclassified").json()["items"][0]["ticker"] == "XYZ"

    filters = "coverage=full&coverage=none&sector=technology&industry=Semiconductors"
    scoped = client.get("/api/companies/categories?" + filters).json()
    assert scoped["total"] == 2 and scoped["sectors"] == {"Technology": 2}
    assert scoped["industries"] == {"Semiconductors": 2}
    by_cap = client.get(
        "/api/companies?" + filters + "&sort_by=market_cap_usd&limit=1&offset=1"
    ).json()
    assert by_cap["total"] == 2 and by_cap["items"][0]["ticker"] == "NVDA"
    beyond = client.get("/api/companies?" + filters + "&offset=2").json()
    assert beyond["total"] == 2 and beyond["items"] == []
    ordered = client.get("/api/companies?sort_by=market_cap_usd&order=desc").json()
    assert [r["ticker"] for r in ordered["items"]] == ["NVDA", "NVB", "NV", "XYZ"]
    numeric = "filter=pe_ratio:lt:20&filter=gross_margin_pct:gt:60"
    screened = client.get("/api/companies?" + numeric).json()
    assert screened["total"] == 1 and screened["items"][0]["ticker"] == "NVDA"
    assert client.get("/api/companies/categories?" + numeric).json()["total"] == 1
    assert client.get("/api/companies?filter=pe_ratio:lt:13.72").json()["total"] == 0
    assert client.get("/api/companies?filter=pe_ratio:lte:13.72").json()["total"] == 1
    assert (
        client.get("/api/companies?filter=pe_ratio:eq:13.72&ttm_available=true").json()["total"]
        == 1
    )
    assert (
        client.get("/api/companies?filter=pe_ratio:gte:0&ttm_available=false").json()["total"] == 0
    )
    assert client.get("/api/companies?filter=market_cap_usd:lte:0").json()["total"] == 0

    repo = CompanyRepository(pg_db)
    companies = list(iter_companies(screening_files, date(2025, 3, 1)))
    with pytest.raises(psycopg.errors.UniqueViolation):
        repo.replace([companies[0], companies[0]])
    assert client.get("/api/companies").json()["total"] == 4
    repo.replace(companies[:1])
    assert client.get("/api/companies").json()["total"] == 1


def test_run_filters_and_empty_pages_use_the_persistent_archive(
    pg_db: DatabaseManager, pg_test_database_url: str
) -> None:
    repo = AnalysisRunRepository(pg_db)
    for run_id, mode, tickers, status in [
        ("a", "peer_compare", ["NVDA", "BRK.B"], "verified"),
        ("b", "peer_compare", ["AMD", "BRK-B"], "verified"),
        ("c", "peer_compare", ["AMD", "BRK-B"], "flagged"),
        ("d", "single_stock", ["BRK-B"], "verified"),
        ("e", "peer_compare", ["NVDA", "AMD"], "verified"),
    ]:
        repo.save(
            {
                "run_id": run_id,
                "created_at": "2026-12-11T22:00:00+00:00",
                "report": {"mode": mode, "tickers": tickers, "verification": {"status": status}},
            }
        )
    client = TestClient(
        create_app(runtime=build_runtime(settings=Settings(DATABASE_URL=pg_test_database_url))),
        base_url="http://localhost",
    )
    path = "/api/runs?ticker=brk.b&mode=peer_compare&verification_status=verified&limit=1"
    for offset, expected in enumerate([["b"], ["a"], []]):
        page = client.get(path + f"&offset={offset}")
        assert page.headers["x-run-source"] == "postgres"
        assert page.headers["x-total-count"] == "2"
        assert [r["run_id"] for r in page.json()] == expected
    assert client.get("/api/runs?ticker=BRK").json() == []


async def test_schedule_single_flight_and_failure_retains_snapshot(
    pg_db: DatabaseManager,
    pg_test_database_url: str,
    screening_files: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio
    import json
    from datetime import UTC, datetime, timedelta

    import httpx

    from finlens.agents import catalog
    from finlens.agents.catalog import refresh_catalog
    from finlens.providers import screening
    from finlens.providers.screening import DATA_SETS, NASDAQ_URL, SEC_BULK_URL
    from finlens.providers.sec_edgar import SEC_TICKERS_URL
    from finlens.providers.sec_statements import SEC_DATA_SET_URL, data_set_quarters

    data_set = screening_files / "data_set.zip"
    with ZipFile(data_set, "w") as archive:
        for table in ("sub.txt", "pre.txt", "num.txt"):
            archive.writestr(table, "adsh\n")
    data_sets = [
        SEC_DATA_SET_URL.format(year=year, quarter=quarter)
        for year, quarter in data_set_quarters(datetime.now(UTC).date(), DATA_SETS)
    ]
    files = dict.fromkeys(data_sets, data_set) | {
        SEC_TICKERS_URL: screening_files / "company_tickers.json",
        NASDAQ_URL: screening_files / "nasdaq.json",
        SEC_BULK_URL: screening_files / "companyfacts.zip",
    }
    downloads: list[str] = []
    fail = False

    def source(_transport: httpx.HTTPTransport, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        downloads.append(url)
        if fail:
            return httpx.Response(503, text="internal failure")
        if request.headers.get("If-Modified-Since"):
            return httpx.Response(304)
        return httpx.Response(
            200,
            content=files[url].read_bytes(),
            headers={"Last-Modified": "Sat, 12 Dec 2026 05:52:13 GMT"},
        )

    filings: list[str] = []

    async def no_filing(
        _transport: httpx.AsyncHTTPTransport, request: httpx.Request
    ) -> httpx.Response:
        filings.append(str(request.url))
        return httpx.Response(404)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", source)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", no_filing)
    runtime = build_runtime(settings=Settings(DATABASE_URL=pg_test_database_url))
    updater = runtime.catalog
    assert updater and runtime.company_repo
    repo, sec = runtime.company_repo, runtime.sec
    assert sec
    with repo.refresh_lock() as locked:
        assert locked and refresh_catalog(repo, sec) == "busy"
    assert not downloads
    # Keep fixture fiscal years current even when the suite runs years later.
    with ZipFile(files[SEC_BULK_URL]) as archive:
        payload = json.loads(archive.read("CIK0001045810.json"))
    delta = datetime.now(UTC).year - 2025
    for entry in payload["facts"]["us-gaap"].values():
        for group in entry["units"].values():
            for row in group:
                for key in ("start", "end", "filed"):
                    if key in row:
                        stamp = date.fromisoformat(row[key])
                        row[key] = (stamp + timedelta(days=365 * delta)).isoformat()
    with ZipFile(files[SEC_BULK_URL], "w") as archive:
        archive.writestr("CIK0001045810.json", json.dumps(payload))

    app = create_app(runtime=runtime, schedule_market=True)
    async with app.router.lifespan_context(app):
        async with asyncio.timeout(5):
            while updater.task is None:
                await asyncio.sleep(0.01)
            await updater.task
        assert updater.status.trigger == "scheduled" and updater.status.stage == "published"
        assert len(downloads) == 3 + DATA_SETS
        assert repo.state().companies == 4
        # The data sets of this test are empty, so the import turns to the 10-K itself
        assert [url.rsplit("/", 1)[1] for url in filings] == ["FilingSummary.xml"]
        assert refresh_catalog(repo, sec, due=datetime.now(UTC) - timedelta(hours=1)) == "current"
        assert len(downloads) == 3 + DATA_SETS
        manual = updater.start()
        assert updater.start() is manual
        await updater.task
        assert manual.stage == "unchanged" and len(downloads) == 6 + DATA_SETS
        with monkeypatch.context() as changed_rules:
            for module in (catalog, screening):
                changed_rules.setattr(module, "rules_hash", lambda: "changed")
            due = datetime.now(UTC) - timedelta(hours=1)
            # An import runs off the event loop, as in the updater
            published = await asyncio.to_thread(refresh_catalog, repo, sec, due=due)
            assert published == "published"
            assert refresh_catalog(repo, sec, due=due) == "current"
        fail = True
        failed = updater.start()
        await updater.task
        assert failed.state == "failed" and failed.error and "internal failure" not in failed.error
        assert repo.state().companies == 4
        assert repo.get("NVDA") is not None


def test_report_freshness_compares_fiscal_periods_without_fetching(
    pg_db: DatabaseManager,
    pg_test_database_url: str,
    screening_files: Path,
) -> None:
    companies = list(iter_companies(screening_files, date(2025, 3, 1)))
    runtime = build_runtime(settings=Settings(DATABASE_URL=pg_test_database_url))
    client = TestClient(create_app(runtime=runtime), base_url="http://localhost")
    archive = AnalysisRunRepository(pg_db)
    archive.save(
        {
            "run_id": "test",
            "query": "q",
            "created_at": "2025-02-14T01:00:00Z",
            "report": {"mode": "peer_compare", "tickers": ["NVDA", "NV.A", "UNKNOWN"]},
            "annual_history": {"NVDA": [{"period_end": "2024-01-28"}]},
            "price_series": {"NVDA": [{"date": "2025-02-13"}]},
        }
    )
    url = "/api/runs/test/freshness"
    assert client.get(url).status_code == 503
    repo = CompanyRepository(pg_db)
    repo.replace(companies)
    body = client.get(url).json()
    assert body["catalog_as_of_date"] == "2025-03-01"
    first, second, third = body["companies"]
    assert first["newer_annual_available"] is True and first["last_price_date"] == "2025-02-13"
    assert first["catalog_fy_end"] == client.get("/api/companies/NVDA").json()["latest_fy_end"]
    assert second["ticker"] == "NV-A" and second["newer_annual_available"] is None
    assert third["catalog_fy_end"] is None and third["newer_annual_available"] is None
    assert repo.annual_periods(["NV-A", "UNKNOWN"])[1] == {"NV-A": None}
    assert runtime.llm_client.call_records == []
