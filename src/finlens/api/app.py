"""FastAPI application factory with CORS, healthcheck, and modular route mounting."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from finlens import __version__
from finlens.api.deps import AppRuntime, build_runtime
from finlens.api.routes.analyze import router as analyze_router
from finlens.api.routes.llmops import router as llmops_router


def create_app(*, runtime: AppRuntime | None = None) -> FastAPI:
    """Create and configure the FinLens FastAPI application."""
    app = FastAPI(
        title="FinLens API",
        description="Verifiable US Equity Financial Analysis Multi-Agent API",
        version=__version__,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:3000",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.state.runtime = runtime or build_runtime()
    app.include_router(analyze_router)
    app.include_router(llmops_router)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    return app
