"""The page of the Vue app, and the built files at /public/ (app/routers/front_end.py)."""

from pathlib import Path

import httpx2
import pytest

from app.core.config import Settings
from app.routers.front_end import APP_PAGES

PAGE = "<!DOCTYPE html><html><body><div id=app></div></body></html>"


@pytest.fixture
def static_dir(tmp_path: Path, settings_overrides: dict) -> Path:
    """A built front end, as `./dev build` leaves it."""
    (tmp_path / "index.html").write_text(PAGE)
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "index-abc123.js").write_text("console.log(1)")
    (tmp_path / "css").mkdir()
    (tmp_path / "css" / "app.css").write_text("body {}")
    (tmp_path / "favicon.ico").write_bytes(b"\x00\x00\x01\x00")
    settings_overrides["static_dir"] = str(tmp_path)
    return tmp_path


@pytest.mark.parametrize("path", APP_PAGES)
async def test_each_page_of_the_app_is_the_built_page(
    anonymous_client: httpx2.AsyncClient, static_dir: Path, path: str
):
    # No session cookie: nobody needs to be logged in to get the page. The app then asks GET /me
    r = await anonymous_client.get(path)

    assert r.status_code == 200
    assert r.text == PAGE
    assert r.headers["content-type"].startswith("text/html")


async def test_the_page_is_checked_again_each_time(anonymous_client: httpx2.AsyncClient, static_dir: Path):
    # A deploy changes the page (it names the new files), so the browser must not use a copy it has without asking
    r = await anonymous_client.get("/")

    assert r.headers["cache-control"] == "no-cache"
    assert "etag" in r.headers


async def test_an_unchanged_page_is_a_304(anonymous_client: httpx2.AsyncClient, static_dir: Path):
    first = await anonymous_client.get("/projects")

    r = await anonymous_client.get("/projects", headers={"If-None-Match": first.headers["etag"]})

    assert r.status_code == 304
    assert r.headers["cache-control"] == "no-cache"


async def test_the_page_answers_head(anonymous_client: httpx2.AsyncClient, static_dir: Path):
    r = await anonymous_client.head("/")

    assert r.status_code == 200
    assert r.content == b""


async def test_without_a_build_the_page_says_how_to_make_one(
    anonymous_client: httpx2.AsyncClient, tmp_path: Path, settings_overrides: dict
):
    settings_overrides["static_dir"] = str(tmp_path / "missing")

    r = await anonymous_client.get("/")

    assert r.status_code == 503
    assert "./dev build" in r.text


async def test_hashed_assets_are_kept_for_a_year(anonymous_client: httpx2.AsyncClient, static_dir: Path):
    r = await anonymous_client.get("/public/assets/index-abc123.js")

    assert r.status_code == 200
    assert r.text == "console.log(1)"
    assert r.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert "javascript" in r.headers["content-type"]


@pytest.mark.parametrize("path", ["/public/css/app.css", "/public/favicon.ico", "/public/index.html"])
async def test_files_with_fixed_names_get_no_cache_control(
    anonymous_client: httpx2.AsyncClient, static_dir: Path, path: str
):
    # The browser decides when to ask again, and a new build is seen when it does
    r = await anonymous_client.get(path)

    assert r.status_code == 200
    assert "cache-control" not in r.headers


async def test_a_missing_file_is_a_404(anonymous_client: httpx2.AsyncClient, static_dir: Path):
    r = await anonymous_client.get("/public/assets/gone-123.js")

    assert r.status_code == 404


@pytest.mark.parametrize(
    "path", ["/public/../secret.txt", "/public/%2e%2e/secret.txt", "/public/assets/..%2f..%2fsecret.txt"]
)
async def test_no_file_outside_the_folder_is_served(anonymous_client: httpx2.AsyncClient, static_dir: Path, path: str):
    (static_dir.parent / "secret.txt").write_text("secret")

    r = await anonymous_client.get(path)

    assert r.status_code == 404
    assert "secret" not in r.text


async def test_the_built_files_are_gzipped(anonymous_client: httpx2.AsyncClient, static_dir: Path):
    # The JavaScript of the app is most of what a first visit downloads
    # Bytes, not text: Windows would write "\r\n"
    (static_dir / "assets" / "vendor-abc123.js").write_bytes(b"var x = 1;\n" * 1000)

    r = await anonymous_client.get("/public/assets/vendor-abc123.js", headers={"Accept-Encoding": "gzip"})

    assert r.headers["content-encoding"] == "gzip"
    assert int(r.headers["content-length"]) < 11000
    assert r.content == b"var x = 1;\n" * 1000


async def test_small_files_are_not_gzipped(anonymous_client: httpx2.AsyncClient, static_dir: Path):
    r = await anonymous_client.get("/public/css/app.css", headers={"Accept-Encoding": "gzip"})

    assert "content-encoding" not in r.headers


async def test_a_browser_that_opens_a_page_that_does_not_exist_gets_the_404_page(anonymous_client: httpx2.AsyncClient):
    r = await anonymous_client.get("/no-such-page", headers={"Accept": "text/html,application/xhtml+xml,*/*;q=0.8"})

    assert r.status_code == 404
    assert r.headers["content-type"].startswith("text/html")
    assert "<h1>Page Not Found</h1>" in r.text


@pytest.mark.parametrize("path", ["/no-such-page", "/sso", "/adr/key", "/metrics", "/callback/formClient"])
async def test_an_api_call_to_a_path_that_does_not_exist_gets_json(anonymous_client: httpx2.AsyncClient, path: str):
    # Including paths that the app called once and that no longer exist
    r = await anonymous_client.get(path, headers={"Accept": "application/json"})

    assert r.status_code == 404
    assert r.json()["status"] == "failure"


# ---- The CSS of the login and 404 pages


def css_link(page: str) -> str:
    start = page.index('href="/public/css/app.css')
    return page[start + len('href="') : page.index('"', start + len('href="'))]


async def test_the_login_page_names_the_css_by_its_content(anonymous_client: httpx2.AsyncClient, static_dir: Path):
    # css/app.css has a fixed name. A browser may keep it without asking again (the Kotlin app sent it with no
    # Cache-Control too), so the link changes with the content and a new deploy's CSS is not hidden by an old copy
    first = css_link((await anonymous_client.get("/login")).text)
    (static_dir / "css" / "app.css").write_text("body { color: red }")
    second = css_link((await anonymous_client.get("/login")).text)

    assert first.startswith("/public/css/app.css?v=")
    assert second.startswith("/public/css/app.css?v=")
    assert first != second
    assert (await anonymous_client.get(second)).text == "body { color: red }"


async def test_without_a_build_the_login_page_links_to_the_css_as_it_is(
    anonymous_client: httpx2.AsyncClient, settings_overrides: dict, tmp_path: Path
):
    settings_overrides["static_dir"] = str(tmp_path / "missing")

    assert css_link((await anonymous_client.get("/login")).text) == "/public/css/app.css"


async def test_the_404_page_names_the_css_by_its_content(
    anonymous_client: httpx2.AsyncClient, static_dir: Path, monkeypatch: pytest.MonkeyPatch
):
    # The exception handler cannot use dependencies, so it reads the settings itself
    monkeypatch.setattr("app.core.errors.get_settings", lambda: Settings(static_dir=str(static_dir)))

    r = await anonymous_client.get("/no-such-page", headers={"Accept": "text/html"})

    assert r.status_code == 404
    assert css_link(r.text).startswith("/public/css/app.css?v=")
