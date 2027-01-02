from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from codebs.api.routes.health import router as health_router
from codebs.api.routes.landing import router as landing_router
from codebs.api.routes.repos import router as repos_router
from codebs.config import get_settings
from codebs.rag.store import RepoStore

_UI_DIR = Path(__file__).resolve().parents[1] / "ui"


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title=settings.app_name, version=settings.app_version)
    app.state.repo_store = RepoStore(max_repos=settings.max_indexed_repos)
    app.mount("/static", StaticFiles(directory=_UI_DIR), name="static")
    app.include_router(health_router)
    app.include_router(landing_router)
    app.include_router(repos_router)
    return app