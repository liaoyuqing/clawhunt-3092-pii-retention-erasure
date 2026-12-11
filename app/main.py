"""FastAPI application: /privacy page, erasure API and admin API."""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse

from app.api import admin, privacy

APP_DIR = Path(__file__).resolve().parent
PRIVACY_PAGE = APP_DIR / "templates" / "privacy.html"


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        scheduler = None
        from app.config import get_settings

        if get_settings().scheduler_enabled:
            from app.tasks import start_scheduler

            scheduler = start_scheduler()
        try:
            yield
        finally:
            if scheduler is not None:
                scheduler.shutdown(wait=False)

    app = FastAPI(title="Site privacy service", version="1.0.0", lifespan=lifespan)
    app.include_router(privacy.router)
    app.include_router(admin.router)

    @app.get("/healthz")
    def healthz() -> dict:
        return {"status": "ok"}

    @app.get("/privacy", response_class=HTMLResponse)
    def privacy_page() -> str:
        return PRIVACY_PAGE.read_text(encoding="utf-8")

    return app


app = create_app()
