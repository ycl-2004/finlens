"""FastAPI application factory: CORS, healthcheck, the API routes and the built web client."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager, suppress
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict

from finlens import __version__
from finlens.api.deps import AppRuntime, build_runtime
from finlens.api.routes.analyze import router as analyze_router
from finlens.api.routes.companies import router as companies_router
from finlens.api.routes.llmops import router as llmops_router

_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]


# The names a browser on this machine uses for the API. A page on another domain that points
# its DNS at this machine sends that domain as Host and is refused before any route runs.
LOCAL_HOSTS = ("localhost", "127.0.0.1", "[::1]")


class Health(BaseModel):
    """That the process answers, and what a report needs. No setting's value is given."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"]
    version: str
    database_reachable: bool
    company_index_published: bool
    company_index_checked_at: datetime | None
    model_key_configured: bool
    sec_user_agent_placeholder: bool


async def _health(services: AppRuntime) -> Health:
    reachable, index = False, None
    if services.company_repo is not None:
        try:
            index = await asyncio.to_thread(services.company_repo.state)
            reachable = True
        except psycopg.errors.UndefinedTable:
            reachable = True  # the server answers; `finlens db-init` has not run
        except psycopg.Error:
            pass  # unreachable is the answer
    return Health(
        status="ok",
        version=__version__,
        database_reachable=reachable,
        company_index_published=index is not None and index.companies > 0,
        company_index_checked_at=index.checked_at if index else None,
        model_key_configured=services.settings.model_key_configured,
        sec_user_agent_placeholder=services.settings.sec_user_agent_is_placeholder,
    )


def _check_origin(request: Request) -> None:
    # A simple cross-origin form POST can start expensive work even when CORS hides the response.
    origin = request.headers.get("origin")
    if (
        request.method == "POST"
        and origin
        and origin not in _ORIGINS
        and origin != str(request.base_url).rstrip("/")
    ):
        raise HTTPException(403, "Unrecognized browser origin.")


def _serve_web(app: FastAPI, dist: Path) -> None:
    """Serve the built web client beside the API.

    Its files are sent as built. Any other address outside `/api` gets `index.html`, and the
    client's own router shows the page, so a reload or a pasted link opens where it points.
    """
    if (dist / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="web-assets")

    @app.get("/{page:path}", include_in_schema=False)
    async def web_page(page: str) -> FileResponse:
        if page == "api" or page.startswith("api/"):
            raise HTTPException(404, "Not Found")
        # Asset names carry a content hash; the page that names them must not be cached
        return FileResponse(dist / "index.html", headers={"Cache-Control": "no-cache"})


def create_app(
    *,
    runtime: AppRuntime | None = None,
    schedule_market: bool = False,
    extra_hosts: Sequence[str] = (),
    web_dist: Path | None = None,
) -> FastAPI:
    """Create and configure the FinLens FastAPI application.

    `extra_hosts` adds Host names to accept besides `LOCAL_HOSTS`, for a server bound to
    another address. `web_dist` is the built web client to serve; without a build in it the
    application is the API alone.
    """
    services = runtime or build_runtime()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        catalog = services.catalog
        scheduler = None
        if schedule_market and catalog:
            catalog.scheduled = True
            scheduler = asyncio.create_task(catalog.schedule())
        try:
            yield
        finally:
            if scheduler:
                scheduler.cancel()
                await asyncio.gather(scheduler, return_exceptions=True)
            await services.jobs.close()
            if catalog:
                catalog.scheduled = False
                if catalog.task and not catalog.task.done():
                    catalog.task.cancel()
                    with suppress(TimeoutError):
                        await asyncio.wait_for(
                            asyncio.gather(catalog.task, return_exceptions=True), timeout=5.0
                        )

    app = FastAPI(
        lifespan=lifespan,
        dependencies=[Depends(_check_origin)],
        title="FinLens API",
        description="Verifiable US Equity Financial Analysis Multi-Agent API",
        version=__version__,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Total-Count", "X-Run-Source", "Location", "Content-Disposition"],
    )

    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=[*LOCAL_HOSTS, *extra_hosts], www_redirect=False
    )

    app.state.runtime = services
    app.include_router(analyze_router)
    app.include_router(companies_router)
    app.include_router(llmops_router)

    @app.get("/health")
    async def health() -> Health:
        return await _health(services)

    if web_dist is not None and (web_dist / "index.html").is_file():
        _serve_web(app, web_dist)  # last: its catch-all route must not shadow the ones above
    return app


def api_contract() -> dict[str, Any]:
    """The OpenAPI document of the API. The web client's types are generated from it."""
    return create_app().openapi()
