import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import DEFAULT_FRONTEND_DIST, create_app

INDEX = "<!doctype html><title>shell</title><div id=root></div>"


@pytest.fixture
def dist(tmp_path: Path) -> Path:
    d = tmp_path / "dist"
    (d / "assets").mkdir(parents=True)
    (d / "index.html").write_text(INDEX)
    (d / "assets" / "app-abc123.js").write_text("console.log('app')")
    (d / "favicon.svg").write_text("<svg/>")
    (tmp_path / "secret.txt").write_text("TOP-SECRET-OUTSIDE-DIST")
    return d


@pytest.fixture
def web(dist: Path) -> TestClient:
    return TestClient(create_app(frontend_dist=dist))


def test_root_and_client_side_routes_get_the_html_shell_with_csp(web: TestClient) -> None:
    for path in ("/", "/clients", "/clients/123/edit", "/login"):
        response = web.get(path)
        assert response.status_code == 200, path
        assert response.text == INDEX
        csp = response.headers["content-security-policy"]
        assert "default-src 'self'" in csp and "frame-ancestors 'none'" in csp
        assert response.headers["cache-control"] == "no-store"  # the shell must never go stale


def test_hashed_assets_are_cached_for_a_year_and_served_as_files(web: TestClient) -> None:
    response = web.get("/assets/app-abc123.js")
    assert response.status_code == 200
    assert response.text == "console.log('app')"
    assert "immutable" in response.headers["cache-control"]
    assert response.headers["x-content-type-options"] == "nosniff"


def test_top_level_static_files_are_served(web: TestClient) -> None:
    response = web.get("/favicon.svg")
    assert response.status_code == 200 and response.text == "<svg/>"


def test_unknown_api_paths_return_json_404_not_the_html_shell(web: TestClient) -> None:
    for path in ("/api/does-not-exist", "/api/clients/extra/segments", "/api"):
        response = web.get(path)
        assert response.status_code == 404, path
        assert response.json() == {"detail": "Not found"}


def test_real_api_routes_still_win_over_the_catch_all(web: TestClient) -> None:
    assert web.get("/api/health/live").json()["status"] == "ok"
    assert web.get("/api/auth/me").status_code == 401  # a real route, not the shell


@pytest.mark.parametrize(
    "path",
    [
        "/../secret.txt",
        "/..%2fsecret.txt",
        "/%2e%2e/secret.txt",
        "/assets/../../secret.txt",
        "/..%5csecret.txt",
        "/%2e%2e%2fsecret.txt",
    ],
)
def test_path_traversal_cannot_read_files_outside_the_build_folder(
    web: TestClient, path: str
) -> None:
    response = web.get(path)
    assert "TOP-SECRET" not in response.text
    assert response.status_code in (200, 404)


def test_symlink_pointing_outside_the_build_folder_is_not_followed(
    dist: Path, tmp_path: Path
) -> None:
    link = dist / "leak.txt"
    try:
        os.symlink(tmp_path / "secret.txt", link)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not available on this platform")
    response = TestClient(create_app(frontend_dist=dist)).get("/leak.txt")
    assert "TOP-SECRET" not in response.text
    assert response.text == INDEX  # falls back to the shell


def test_without_a_build_the_app_is_api_only(tmp_path: Path) -> None:
    api_only = TestClient(create_app(frontend_dist=tmp_path / "missing"))
    assert api_only.get("/").status_code == 404
    assert api_only.get("/api/health/live").status_code == 200


def test_default_build_folder_is_frontend_dist_next_to_backend() -> None:
    """Regression: the default pointed one level too high, so a real deployment served no UI
    while every test (which passes the folder explicitly) stayed green."""
    repo_root = DEFAULT_FRONTEND_DIST.parent.parent
    assert DEFAULT_FRONTEND_DIST.name == "dist"
    assert DEFAULT_FRONTEND_DIST.parent.name == "frontend"
    assert (repo_root / "backend" / "app" / "main.py").is_file()
    assert (repo_root / "frontend" / "package.json").is_file()


def test_app_serves_the_ui_from_the_default_location_when_a_build_exists(
    monkeypatch: pytest.MonkeyPatch, dist: Path
) -> None:
    import app.main as main_module

    monkeypatch.setattr(main_module, "DEFAULT_FRONTEND_DIST", dist)
    assert TestClient(create_app()).get("/clients").text == INDEX
