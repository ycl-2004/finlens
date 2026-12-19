"""PostgreSQL snapshot publication, company lookup, facets and numeric screening."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import date
from typing import cast, get_args

from psycopg import Cursor, sql
from psycopg.types.json import Jsonb

from finlens.domain.screener import (
    SCREEN_METRICS,
    CatalogState,
    CompanyCategories,
    CompanyDetail,
    CompanyFilters,
    CompanyMatch,
    CompanyPage,
    CompanyQuery,
    CompanySummary,
    Coverage,
)
from finlens.domain.tickers import canonical_ticker
from finlens.storage.db import DatabaseManager

_UNKNOWN = "Unclassified"
_OPERATORS = {"lt": "<", "lte": "<=", "eq": "=", "gte": ">=", "gt": ">"}
_COLUMNS = sql.SQL(", ").join(map(sql.Identifier, CompanySummary.model_fields))


class CatalogUnavailableError(RuntimeError):
    """The company snapshot has not been populated yet."""


def _metric(key: str) -> sql.Composed:
    return sql.SQL("(metrics ->> {})::double precision").format(sql.Literal(key))


def _where(filters: CompanyFilters) -> tuple[sql.Composed, dict[str, object]]:
    parts: list[sql.Composable] = []
    params: dict[str, object] = {}
    if filters.q:
        params["symbol"] = canonical_ticker(filters.q)
        params["name"] = filters.q
        parts.append(
            sql.SQL("""(
            EXISTS (SELECT 1 FROM unnest(tickers) t WHERE starts_with(t, %(symbol)s))
            OR strpos(lower(company_name), lower(%(name)s)) > 0
        )""")
        )
    if filters.coverage:
        parts.append(sql.SQL("coverage = ANY(%(coverage)s)"))
        params["coverage"] = filters.coverage
    for field, categories in (("sector", filters.sector), ("industry", filters.industry)):
        if categories:
            parts.append(
                sql.SQL("lower(coalesce({}, {})) = ANY({})").format(
                    sql.Identifier(field), sql.Literal(_UNKNOWN), sql.Placeholder(field)
                )
            )
            params[field] = [c.lower() for c in categories]
    if filters.ttm_available is not None:
        parts.append(sql.SQL("ttm_available = %(ttm)s"))
        params["ttm"] = filters.ttm_available
    for i, condition in enumerate(filters.conditions):
        name = f"value{i}"
        parts.append(
            sql.SQL("{} {} {}").format(
                _metric(condition.metric), sql.SQL(_OPERATORS[condition.op]), sql.Placeholder(name)
            )
        )
        params[name] = condition.value
    return sql.SQL(" AND ").join(parts or [sql.SQL("TRUE")]), params


def _ordering(query: CompanyQuery) -> sql.Composed:
    order: list[sql.Composable] = []
    if query.sort_by == "relevance":
        if query.q:
            order.append(
                sql.SQL("""CASE
                WHEN %(symbol)s = ANY(tickers) THEN 0
                WHEN EXISTS (SELECT 1 FROM unnest(tickers) t WHERE starts_with(t, %(symbol)s)) THEN 1
                ELSE 2 END""")
            )
        order.append(
            sql.SQL("array_position({}, coverage)").format(sql.Literal(list(get_args(Coverage))))
        )
    else:
        key = (
            _metric(query.sort_by)
            if query.sort_by in SCREEN_METRICS
            else sql.Identifier(query.sort_by)
        )
        direction = sql.SQL("DESC" if query.order == "desc" else "ASC")
        order.append(sql.SQL("{} {} NULLS LAST").format(key, direction))
    order.append(sql.SQL("ticker ASC, cik ASC"))
    return sql.SQL(", ").join(order)


class CompanyRepository:
    """All readers see a single completed market snapshot, including counts and empty pages."""

    def __init__(self, db: DatabaseManager) -> None:
        self._db = db

    @contextmanager
    def refresh_lock(self) -> Iterator[bool]:
        """One downloader across CLI and API processes. Closing the session releases the lock."""
        with self._db.connection() as conn:
            conn.autocommit = True
            row = conn.execute(
                "SELECT pg_try_advisory_lock(hashtext('finlens.company_screen')) AS locked"
            ).fetchone()
            yield bool(row and row["locked"])

    def state(self) -> CatalogState:
        with self._db.connection() as conn:
            row = conn.execute("""
                SELECT s.*, r.checked_at, r.directory_hash, r.facts_modified
                FROM (SELECT count(*) AS companies, max(as_of_date) AS as_of_date FROM company_screen) s
                LEFT JOIN company_refresh r ON r.singleton
            """).fetchone()
        return CatalogState.model_validate(row)

    def mark_unchanged(self) -> None:
        with self._db.connection() as conn:
            conn.execute("UPDATE company_refresh SET checked_at = NOW() WHERE singleton")

    def replace(
        self,
        companies: Sequence[CompanyDetail],
        *,
        directory_hash: str | None = None,
        facts_modified: str | None = None,
    ) -> None:
        if not companies or not any(c.coverage in ("full", "partial") for c in companies):
            raise ValueError("No current SEC financials. Refusing to publish the snapshot.")
        if not any(c.metrics["market_cap_usd"] is not None for c in companies):
            raise ValueError("No matching Nasdaq market caps. Refusing to publish the snapshot.")
        if len({c.as_of_date for c in companies}) != 1:
            raise ValueError("Inconsistent snapshot dates.")
        with self._db.connection() as conn, conn.cursor() as cur:
            # DELETE and COPY commit together. Concurrent readers can still use the old rows.
            cur.execute("LOCK TABLE company_screen IN SHARE ROW EXCLUSIVE MODE")
            cur.execute("DELETE FROM company_screen")
            with cur.copy(
                sql.SQL("COPY company_screen ({}, metric_details) FROM STDIN").format(_COLUMNS)
            ) as copy:
                for company in companies:
                    row = company.model_dump(mode="json", exclude={"warnings"})
                    values = [
                        Jsonb(row[k]) if k == "metrics" else row[k]
                        for k in CompanySummary.model_fields
                    ]
                    copy.write_row([*values, Jsonb(row["metric_details"])])
            cur.execute(
                """
                INSERT INTO company_refresh (checked_at, directory_hash, facts_modified)
                VALUES (NOW(), %s, %s)
                ON CONFLICT (singleton) DO UPDATE SET checked_at = EXCLUDED.checked_at,
                    directory_hash = EXCLUDED.directory_hash, facts_modified = EXCLUDED.facts_modified
            """,
                (directory_hash, facts_modified),
            )

    @contextmanager
    def _snapshot(self) -> Iterator[tuple[Cursor[dict[str, object]], date]]:
        with self._db.connection() as conn, conn.cursor() as cur:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            cur.execute("SELECT as_of_date FROM company_screen LIMIT 1")
            row = cur.fetchone()
            if row is None or not isinstance(row["as_of_date"], date):
                raise CatalogUnavailableError(
                    "Run finlens refresh-companies to build the company index."
                )
            yield cur, row["as_of_date"]

    def annual_periods(self, tickers: list[str]) -> tuple[date, dict[str, date | None]]:
        """Read only the most recent annual periods for all requested share classes."""
        symbols = [canonical_ticker(t) for t in tickers]
        with self._snapshot() as (cur, snapshot_date):
            cur.execute(
                """
                SELECT symbol, latest_fy_end FROM company_screen, unnest(tickers) AS symbol
                WHERE tickers && %(symbols)s::text[] AND symbol = ANY(%(symbols)s::text[])
                """,
                {"symbols": symbols},
            )
            periods = {str(row["symbol"]): cast(date | None, row["latest_fy_end"]) for row in cur}
        return snapshot_date, periods

    def get(self, ticker: str) -> CompanyDetail | None:
        with self._snapshot() as (cur, _):
            cur.execute(
                "SELECT * FROM company_screen WHERE tickers @> %s::text[]",
                ([canonical_ticker(ticker)],),
            )
            row = cur.fetchone()
        return (
            CompanyDetail.model_validate({**row, "matched_ticker": canonical_ticker(ticker)})
            if row
            else None
        )

    def search(self, query: CompanyQuery) -> CompanyPage:
        where, params = _where(query)
        with self._snapshot() as (cur, snapshot_date):
            cur.execute(
                sql.SQL("SELECT count(*) AS total FROM company_screen WHERE {}").format(where),
                params,
            )
            total = cur.fetchone()
            assert total is not None and isinstance(total["total"], int)
            cur.execute(
                sql.SQL(
                    "SELECT {} FROM company_screen WHERE {} ORDER BY {} LIMIT %(limit)s OFFSET %(offset)s"
                ).format(_COLUMNS, where, _ordering(query)),
                {**params, "limit": query.limit, "offset": query.offset},
            )
            items = [CompanyMatch.model_validate(row) for row in cur]
        if query.q:
            prefix = canonical_ticker(query.q)
            for company in items:
                company.matched_ticker = (
                    prefix
                    if prefix in company.tickers
                    else next((t for t in company.tickers if t.startswith(prefix)), None)
                )
        return CompanyPage(
            items=items,
            total=total["total"],
            offset=query.offset,
            limit=query.limit,
            as_of_date=snapshot_date,
        )

    def categories(self, filters: CompanyFilters) -> CompanyCategories:
        where, params = _where(filters)
        metrics = sql.SQL(", ").join(
            sql.SQL("count(metrics ->> {}) AS {}").format(sql.Literal(key), sql.Identifier(key))
            for key in SCREEN_METRICS
        )
        with self._snapshot() as (cur, snapshot_date):
            cur.execute(
                sql.SQL("""
                SELECT coverage, sector, industry, count(*) AS companies,
                       sum(cardinality(tickers)) AS symbols, {}
                FROM company_screen WHERE {}
                GROUP BY coverage, sector, industry
                ORDER BY sector, industry
            """).format(metrics, where),
                params,
            )
            groups = cur.fetchall()
        counts: Counter[Coverage] = Counter(dict.fromkeys(get_args(Coverage), 0))
        sectors: Counter[str] = Counter()
        industries: Counter[str] = Counter()
        available = dict.fromkeys(SCREEN_METRICS, 0)
        symbols = 0
        for group in groups:
            n = group["companies"]
            assert isinstance(n, int) and isinstance(group["symbols"], int)
            symbols += group["symbols"]
            tier = cast(Coverage, group["coverage"])
            assert tier in counts
            counts[tier] += n
            sectors[str(group["sector"] or _UNKNOWN)] += n
            industries[str(group["industry"] or _UNKNOWN)] += n
            for key in available:
                count = group[key]
                assert isinstance(count, int)
                available[key] += count
        return CompanyCategories(
            total=counts.total(),
            ticker_count=symbols,
            as_of_date=snapshot_date,
            coverage=dict(counts),
            sectors=dict(sectors),
            industries=dict(industries),
            metric_units=SCREEN_METRICS,
            metric_counts=available,
        )
