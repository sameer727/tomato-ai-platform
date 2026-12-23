"""Unified single-origin Edge app mounting Gateway, Control API, Refund Agent, Simulator, and Admin UI."""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from packages.contracts.config import get_settings
from packages.contracts.models import TomatoError
from packages.storage.db import get_db
from db.seed.seed import seed_all
from services.control.app import create_control_app
from services.gateway.app import create_gateway_app, get_breaker, get_trace_pipeline
from services.refund_agent.app import create_agent_app

_DIST_DIR = Path(__file__).resolve().parents[2] / "apps" / "admin" / "dist"


def create_edge_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        settings = get_settings()
        db = get_db()
        seed_all(db)
        _breaker = get_breaker()
        _breaker.failure_threshold = settings.breaker_failure_threshold
        _breaker.window_seconds = settings.breaker_window_seconds
        _breaker.open_seconds = settings.breaker_open_seconds
        pipeline = get_trace_pipeline(db)
        pipeline.start()
        yield
        await pipeline.stop()

    app = FastAPI(title="Tomato AI Platform (Single Origin)", version="1.0.0", lifespan=lifespan)

    @app.exception_handler(TomatoError)
    async def tomato_error_handler(_request: Request, exc: TomatoError):
        return exc.to_response()

    @app.exception_handler(Exception)
    async def generic_error_handler(_request: Request, _exc: Exception):
        return TomatoError(
            500,
            "internal_error",
            "An internal server error occurred.",
            error_type="server_error",
        ).to_response()

    import os

    raw_origins = os.getenv("CORS_ALLOW_ORIGINS", "").strip()
    if raw_origins:
        allow_origins = [o.strip() for o in raw_origins.split(",") if o.strip()]
    elif get_settings().app_env == "production":
        allow_origins = [get_settings().public_base_url.rstrip("/")]
    else:
        allow_origins = ["http://localhost:8080", "http://127.0.0.1:8080", "http://localhost:5173", "http://127.0.0.1:5173"]

    app.add_middleware(
        CORSMiddleware,
        allow_origins=allow_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Admin-Session", "X-Tomato-Chaos", "X-Tomato-Route", "X-Tomato-Session-Id", "X-Tomato-Eval-Run-Id", "X-Tomato-Strict-Model", "X-Tomato-Shadow"],
        expose_headers=["X-Request-Id", "X-Tomato-Provider", "X-Tomato-Cache", "X-Tomato-Fallback"],
    )

    gw = create_gateway_app()
    ctrl = create_control_app()
    agent = create_agent_app()

    # Route exact public contract paths on one origin
    app.include_router(gw.router)
    app.include_router(ctrl.router)
    app.include_router(agent.router)

    if _DIST_DIR.exists():
        assets_dir = _DIST_DIR / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}")
        async def serve_spa(full_path: str):
            candidate = _DIST_DIR / full_path
            if full_path and candidate.is_file():
                return FileResponse(str(candidate))
            return FileResponse(str(_DIST_DIR / "index.html"))

    return app


app = create_edge_app()
