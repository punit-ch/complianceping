"""Serve the built React app from FastAPI (single-origin deployment).

Why: one origin means no CORS and no cross-site cookie problems, and the session cookie never
leaves the domain. Unknown /api/... paths still return a JSON 404 (never the HTML shell).
"""

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

# Applied to the HTML shell only (the Swagger UI in development needs looser rules).
INDEX_CSP = (
    "default-src 'self'; img-src 'self' data:; object-src 'none'; "
    "base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
)


def mount_spa(app: FastAPI, dist: Path) -> None:
    dist = dist.resolve()
    index = dist / "index.html"
    assets = dist / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")

    # Registered last on purpose: real API routes are matched first.
    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str) -> FileResponse:
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(404, "Not found")
        if full_path:
            candidate = (dist / full_path).resolve()
            # resolve() collapses ".." and follows symlinks; refuse paths landing outside dist.
            if candidate.is_relative_to(dist) and candidate.is_file():
                return FileResponse(candidate)
        # Any other path is a client-side route (e.g. /clients): hand it to the React router.
        return FileResponse(index, headers={"Content-Security-Policy": INDEX_CSP})
