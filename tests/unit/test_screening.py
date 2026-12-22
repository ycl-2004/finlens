"""Offline coverage, bulk join, API validation and in-process history tests."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from itertools import islice
from pathlib import Path
from shutil import copyfile
from typing import Any
from zipfile import ZipFile

import httpx
import pytest
from fastapi.testclient import TestClient

from finlens.api.app import create_app
from finlens.api.deps import build_runtime
from finlens.domain.schemas import CompanyIdentity, MarketSnapshot
from finlens.domain.screener import (
    SCREEN_METRICS,
    CompanyDetail,
    CompanyQuery,
    screen_company,
)
from finlens.providers import screening
from finlens.providers.screening import (
    DATA_SETS,
    NASDAQ_URL,
    SEC_BULK_URL,
    download_sources,
    iter_companies,
    rules_hash,
)
from finlens.providers.sec_edgar import (
    SEC_TICKERS_URL,
    SecEdgarProvider,
    parse_companyfacts_to_annual_statements,
    parse_companyfacts_to_quarterly_statements,
)
from finlens.providers.sec_statements import SEC_DATA_SET_URL, data_set_quarters

pytestmark = pytest.mark.unit


def _data_set_urls(count: int) -> list[str]:
    """Newest first."""
    quarters = islice(data_set_quarters(datetime.now(UTC).date(), count), count)
    return [SEC_DATA_SET_URL.format(year=year, quarter=quarter) for year, quarter in quarters]


@pytest.mark.parametrize("newest_is_published", [True, False])
def test_refresh_downloads_only_bulk_files_and_keeps_sec_contact_private(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, newest_is_published: bool
) -> None:
    contact = "FinLens analyst@example.com"
    names = {
        SEC_TICKERS_URL: "company_tickers.json",
        SEC_BULK_URL: "companyfacts.zip",
        NASDAQ_URL: "nasdaq.json",
    }
    newest, *older = _data_set_urls(DATA_SETS + 1)
    data_sets = [newest, *older[:-1]] if newest_is_published else older
    names |= {url: url.rsplit("/", 1)[1] for url in data_sets}
    requests = []

    def serve_file(_transport: httpx.HTTPTransport, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        requests.append(url)
        assert request.method == "GET"
        if url == NASDAQ_URL:
            assert contact not in request.headers["User-Agent"]
        else:
            assert request.headers["User-Agent"] == contact
        if url == newest and not newest_is_published:
            return httpx.Response(404)
        return httpx.Response(200, content=names[url].encode())

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", serve_file)
    download_sources(tmp_path, contact)
    assert sorted(requests) == sorted({*names, newest})
    assert {f.name: f.read_text() for f in tmp_path.iterdir()} == {n: n for n in names.values()}


def test_bulk_screening_uses_issuer_identity_and_existing_fy_and_ttm_formulas(
    screening_files: Path,
) -> None:
    companies = list(iter_companies(screening_files, date(2025, 3, 1)))
    assert len(companies) == 4
    nvda, dual, unlisted, foreign = companies
    assert dual.tickers == ["NV", "NV-A"]
    assert dual.metrics["market_cap_usd"] is None
    assert dual.reasons == ["no_companyfacts"]
    assert unlisted.sector is None and unlisted.ttm_available is None
    assert foreign.coverage == "none" and foreign.reasons == ["ifrs_only"]
    assert foreign.metrics["market_cap_usd"] == 3_000_000
    assert foreign.metrics["pe_ratio"] is None
    assert nvda.sector == "Technology" and nvda.industry == "Semiconductors"
    assert nvda.coverage == "full" and nvda.ttm_available and not nvda.reasons
    assert nvda.metrics.keys() == SCREEN_METRICS.keys()
    assert nvda.metrics["gross_margin_pct"] == pytest.approx(74.988697)
    assert nvda.metrics["ttm_pe_ratio"] == nvda.metrics["pe_ratio"] == 13.72
    assert nvda.metric_details["market_cap_usd"].provenance.source == "nasdaq"
    assert nvda.metric_details["revenue_usd"].provenance.source == "sec_xbrl"
    assert nvda.metric_details["pe_ratio"].provenance.formula == "market_cap / net_income"
    assert all(m.unit == SCREEN_METRICS[k] for k, m in nvda.metric_details.items())


def test_one_unreadable_company_does_not_stop_the_import(
    screening_files: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def unreadable(**_: object) -> None:
        raise ValueError("a split factor of 0")

    monkeypatch.setattr(
        "finlens.providers.screening.parse_companyfacts_to_quarterly_statements", unreadable
    )
    companies = {c.ticker: c for c in iter_companies(screening_files, date(2025, 3, 1))}
    assert set(companies) == {"NV", "NVB", "NVDA", "XYZ"}
    assert "unreadable_facts" in companies["NVDA"].reasons
    assert "The SEC facts of NVDA cannot be read" in caplog.text


def test_an_unexpected_error_in_one_company_is_logged_and_leaves_the_rest(
    screening_files: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with ZipFile(screening_files / "companyfacts.zip", "a") as archive:
        archive.writestr("CIK0000000001.json", json.dumps({"facts": {"us-gaap": ["no tags"]}}))
    companies = {c.ticker: c for c in iter_companies(screening_files, date(2025, 3, 1))}
    assert set(companies) == {"NV", "NVB", "NVDA", "XYZ"}
    assert companies["NV"].reasons == ["unreadable_facts"]
    assert companies["NVDA"].coverage == "full"
    assert "Unexpected error while processing NV" in caplog.text
    assert "Unexpected errors in 1 of 4 companies: NV (AttributeError)" in caplog.text


def test_a_company_whose_metrics_break_is_listed_without_them(
    screening_files: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken_with_figures(**inputs: Any) -> CompanyDetail:
        if inputs["annuals"]:
            raise ZeroDivisionError("no equity")
        return screen_company(**inputs)

    monkeypatch.setattr(screening, "screen_company", broken_with_figures)
    companies = {c.ticker: c for c in iter_companies(screening_files, date(2025, 3, 1))}
    assert len(companies) == 4
    nvidia = companies["NVDA"]
    assert nvidia.coverage == "none" and nvidia.reasons == ["unreadable_facts"]
    assert nvidia.metrics["market_cap_usd"] == 1e12
    assert "NVDA (ZeroDivisionError)" in caplog.text


def test_an_unexpected_error_in_one_filing_leaves_the_tagged_figures(
    screening_files: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def broken(*_: object) -> None:
        raise TypeError("an odd balance sheet")

    monkeypatch.setattr(SecEdgarProvider, "settle_balances", broken)
    as_of = date(2025, 3, 1)
    tagged = list(iter_companies(screening_files, as_of))
    read = list(iter_companies(screening_files, as_of, SecEdgarProvider(user_agent="FinLens test")))
    assert sorted(read, key=lambda c: c.ticker) == sorted(tagged, key=lambda c: c.ticker)
    assert "NVDA (TypeError)" in caplog.text


def test_unexpected_errors_in_too_many_companies_stop_the_import(
    screening_files: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(**_: object) -> None:
        raise KeyError("fy")

    monkeypatch.setattr(screening, "parse_companyfacts_to_annual_statements", broken)
    with pytest.raises(ValueError, match=r"2 of 4 companies.*Refusing to publish"):
        list(iter_companies(screening_files, date(2025, 3, 1)))


def test_stale_or_missing_financials_do_not_look_like_zero(screening_files: Path) -> None:
    boundary = next(iter_companies(screening_files, date(2026, 7, 26)))
    assert boundary.coverage == "full"
    stale = next(iter_companies(screening_files, date(2026, 7, 27)))
    assert stale.coverage == "stale" and stale.ttm_available is None
    assert set(stale.metric_details) == {"market_cap_usd"}
    assert stale.metrics["gross_margin_pct"] is None


def test_losses_missing_debt_and_old_quarters_are_explicit() -> None:
    identity = CompanyIdentity(ticker="NVDA", cik="0001045810", company_name="NVIDIA CORP")
    raw = json.loads(
        (Path(__file__).parents[1] / "fixtures" / "nvda_companyfacts_sample.json").read_bytes()
    )
    annuals = parse_companyfacts_to_annual_statements(
        ticker=identity.ticker, cik=identity.cik, payload=raw
    )
    quarters = parse_companyfacts_to_quarterly_statements(
        ticker=identity.ticker, cik=identity.cik, payload=raw, annual_statements=annuals
    )
    annuals[-1] = annuals[-1].model_copy(
        update={"total_debt": None, "net_income": -1, "period_end": date(2025, 12, 31)}
    )
    company = screen_company(
        identity=identity,
        tickers=["NVDA"],
        annuals=annuals,
        quarters=quarters,
        market=MarketSnapshot(ticker="NVDA", as_of_date=date(2026, 2, 1), market_cap=1e12),
    )
    assert company.coverage == "partial"
    assert set(company.reasons) == {"missing:total_debt", "no_ttm"}
    assert company.metrics["net_income_usd"] == -1
    for key in ("pe_ratio", "ttm_pe_ratio", "ttm_revenue_usd", "debt_to_equity"):
        assert company.metrics[key] is None and key not in company.metric_details


def test_invalid_source_rows_cannot_silently_change_the_universe(screening_files: Path) -> None:
    path = screening_files / "nasdaq.json"
    data = json.loads(path.read_bytes())
    data["data"]["totalrecords"] = 500
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="truncated"):
        list(iter_companies(screening_files, date(2025, 3, 1)))
    directory = screening_files / "company_tickers.json"
    listings = json.loads(directory.read_bytes())
    listings["9"] = listings["0"]
    directory.write_text(json.dumps(listings))
    with pytest.raises(ValueError, match="duplicate"):
        list(iter_companies(screening_files, date(2025, 3, 1)))


def test_filter_validation_and_openapi_do_not_need_an_import_or_network() -> None:
    query = CompanyQuery(q=" nvda ", filter=["pe_ratio:lt:20", "gross_margin_pct:gt:60"])
    assert query.q == "nvda" and [c.value for c in query.conditions] == [20, 60]
    client = TestClient(create_app(), base_url="http://localhost")
    for param in (
        "filter=unknown:gt:10",
        "filter=pe_ratio:foo:1",
        "filter=pe_ratio:lt:nan",
        "filter=pe_ratio:gte:inf",
        "filter=pe_ratio:gt:1:2",
        "sort_by=bad",
        "offset=-1",
        "limit=101",
        "industry=%20",
        "coverage=bad",
        "q=%00",
        "misspelled=1",
    ):
        assert client.get("/api/companies?" + param).status_code == 422, param
    for param in ("offset=-1", "limit=501", "mode=bad", "verification_status=bad", "ticker=%20"):
        assert client.get("/api/runs?" + param).status_code == 422, param
    paths = client.get("/openapi.json").json()["paths"]
    assert {
        "/api/companies",
        "/api/companies/categories",
        "/api/companies/{ticker}",
    } <= paths.keys()


def test_history_filter_pagination_and_cors_without_postgres() -> None:
    runtime = build_runtime()
    runtime.run_repo = None
    for run_id, mode, tickers, status in [
        ("a", "peer_compare", ["AMD", "BRK.B"], "verified"),
        ("b", "peer_compare", ["NVDA", "BRK-B"], "verified"),
        ("c", "single_stock", ["BRK-B"], "verified"),
        ("d", "peer_compare", ["NVDA", "BRK-B"], "flagged"),
        ("e", "peer_compare", ["NVDA", "AMD"], "verified"),
    ]:
        runtime.runs[run_id] = {
            "run_id": run_id,
            "created_at": "2026-12-10T22:00:00+00:00",
            "report": {"mode": mode, "tickers": tickers, "verification": {"status": status}},
        }
    client = TestClient(create_app(runtime=runtime), base_url="http://localhost")
    path = "/api/runs?ticker=brk.b&mode=peer_compare&verification_status=verified&limit=1"
    page = client.get(path + "&offset=1", headers={"Origin": "http://localhost:5173"})
    assert [r["run_id"] for r in page.json()] == ["a"]
    assert page.headers["x-total-count"] == "2"
    assert page.headers["x-run-source"] == "memory"
    assert "X-Total-Count" in page.headers["access-control-expose-headers"]
    assert client.get(path + "&offset=2").json() == []
    assert client.get("/api/runs?ticker=BRK").json() == []


def test_schedule_deadline_and_offline_catchup() -> None:
    from datetime import timedelta

    from finlens.agents.catalog import daily_window, due_for_refresh
    from finlens.domain.screener import CatalogState

    now = datetime(2026, 12, 13, 9, 59, tzinfo=UTC)
    due, next_run = daily_window(now, 10)
    assert due == datetime(2026, 12, 12, 10, tzinfo=UTC)
    assert next_run == now + timedelta(minutes=1)
    assert daily_window(next_run, 10)[0] == next_run
    assert due_for_refresh(CatalogState(), due)
    stored = CatalogState(
        companies=5,
        as_of_date=due.date(),
        checked_at=now,
        directory_hash=f"{rules_hash()}-directories",
    )
    assert not due_for_refresh(stored, due)
    other_rules = stored.model_copy(update={"directory_hash": "other-directories"})
    assert due_for_refresh(other_rules, due)
    assert due_for_refresh(stored, next_run)
    assert due_for_refresh(stored, next_run + timedelta(days=7))


def test_unchanged_catalog_uses_conditional_sec_download(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from finlens.domain.screener import CatalogState

    last_modified = "Sat, 12 Dec 2026 05:52:13 GMT"
    nasdaq = b"first"
    conditional_supported = True
    bulk_requests: list[str | None] = []

    def serve_file(_transport: httpx.HTTPTransport, request: httpx.Request) -> httpx.Response:
        if str(request.url) == SEC_BULK_URL:
            version = request.headers.get("If-Modified-Since")
            bulk_requests.append(version)
            if version == last_modified and conditional_supported:
                return httpx.Response(304)
            return httpx.Response(200, content=b"archive", headers={"Last-Modified": last_modified})
        return httpx.Response(200, content=nasdaq if str(request.url) == NASDAQ_URL else b"tickers")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", serve_file)
    initial = download_sources(tmp_path, "issuer@example.com")
    assert initial is not None
    state = CatalogState(companies=1, directory_hash=initial[0], facts_modified=initial[1])
    assert download_sources(tmp_path, "issuer@example.com", state) is None
    nasdaq = b"quote changed"
    assert download_sources(tmp_path, "issuer@example.com", state) is not None
    assert bulk_requests == [None, last_modified, None]
    conditional_supported = False
    nasdaq = b"first"
    assert download_sources(tmp_path, "issuer@example.com", state) is None
    monkeypatch.setattr(screening, "rules_hash", lambda: "changed")
    assert download_sources(tmp_path, "issuer@example.com", state) is not None
    assert bulk_requests[-1] is None


def test_rules_hash_follows_the_code_that_computes_the_index(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    package = Path(screening.__file__).parents[1]
    for folder in ("domain", "providers"):
        (tmp_path / folder).mkdir()
        for path in (package / folder).glob("*.py"):
            copyfile(path, tmp_path / folder / path.name)
    monkeypatch.setattr(screening, "__file__", str(tmp_path / "providers" / "screening.py"))
    rules = rules_hash.__wrapped__  # past the cache
    assert rules() == rules_hash()
    (tmp_path / "providers" / "fred.py").write_text("")  # not part of the index
    assert rules() == rules_hash()
    for changed in ("providers/sec_edgar.py", "domain/balance_sheet.py"):
        before = rules()
        with (tmp_path / changed).open("a") as source:
            source.write("# a comment cannot change a figure\n")
            source.flush()
            assert rules() == before
            source.write("ANOTHER_RULE = 1\n")
        assert rules() != before
