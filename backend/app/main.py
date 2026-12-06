from collections.abc import Awaitable, Callable
from pathlib import Path

from fastapi import FastAPI, Request, Response

from app import __version__
from app.api.routes import auth, clients, compliance, documents, health, reminders, tasks, users
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.spa import mount_spa

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    # Upload links carry a secret in the URL path; never leak it through the Referer header.
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}


# <repo>/backend/app/main.py -> parents[2] is the repository root.
DEFAULT_FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


def create_app(frontend_dist: Path | None = None) -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title="CompliancePing API",
        version=__version__,
        # Interactive docs are handy in development; off in production by default.
        docs_url=None if settings.is_production else "/api/docs",
        redoc_url=None,
        openapi_url=None if settings.is_production else "/api/openapi.json",
    )

    @app.middleware("http")
    async def add_security_headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        if request.url.path.startswith("/assets/"):
            # Build output has content-hashed file names, so it is safe to cache "forever".
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response

    app.include_router(health.router, prefix="/api")
    app.include_router(auth.router, prefix="/api")
    app.include_router(clients.router, prefix="/api")
    app.include_router(users.router, prefix="/api")
    app.include_router(compliance.router, prefix="/api")
    app.include_router(tasks.router, prefix="/api")
    app.include_router(documents.router, prefix="/api")
    app.include_router(reminders.router, prefix="/api")

    dist = frontend_dist or settings.frontend_dist_dir or DEFAULT_FRONTEND_DIST
    if (dist / "index.html").is_file():
        mount_spa(app, dist)  # must come after every API route
    return app


app = create_app()
