"""FastAPI application factory with CORS, healthcheck, and modular route mounting."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware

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


def create_app(
    *,
    runtime: AppRuntime | None = None,
    schedule_market: bool = False,
    extra_hosts: Sequence[str] = (),
) -> FastAPI:
    """Create and configure the FinLens FastAPI application.

    `extra_hosts` adds Host names to accept besides `LOCAL_HOSTS`, for a server bound to
    another address.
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
                if catalog.task:
                    await catalog.task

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
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    return app
