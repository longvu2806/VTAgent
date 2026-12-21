"""The VTAgent HTTP API: /api/v1/..., signed in by session cookie or bearer token."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse

from api.deps import services
from api.routers.v1 import auth, chat, documents
from services.container import Services

API_PREFIX = "/api/v1"


def create_app(svc: Services, web_dir: Path | None = None) -> FastAPI:
    """``web_dir``: the built web UI (web/dist), served at / when given."""
    # No /docs or /redoc: they load Swagger and ReDoc from a CDN, and the service runs offline. The schema stays at
    # /openapi.json.
    app = FastAPI(title="VTAgent", version="1.0", docs_url=None, redoc_url=None)
    app.state.services = svc

    v1 = APIRouter(prefix=API_PREFIX)

    @v1.get("/health")
    def health(s: Services = Depends(services)) -> dict:
        with s.db.transaction() as conn:
            conn.execute("SELECT 1")
        return {"status": "ok"}

    for module in (auth, documents, chat):
        v1.include_router(module.router)
    app.include_router(v1)
    if web_dir is not None and (web_dir / "index.html").exists():
        _serve_ui(app, web_dir.resolve())
    return app


def _serve_ui(app: FastAPI, root: Path) -> None:
    """The files of the built UI; any other path gets index.html, whose router shows the page."""

    @app.get("/{path:path}", include_in_schema=False)
    def ui(path: str) -> FileResponse:
        if path.startswith("api/"):
            raise HTTPException(404, "no such route")
        file = (root / path).resolve()
        if path and file.is_file() and file.is_relative_to(root):  # never a file outside the UI
            return FileResponse(file)
        return FileResponse(root / "index.html", headers={"cache-control": "no-cache"})
