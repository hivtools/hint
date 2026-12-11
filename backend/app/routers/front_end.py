"""The front end: its HTML pages, and the files the build makes, at /public/.

The front-end build (`./dev build`) writes everything to one folder, `static_dir`:

- The pages, which have the tags that load their built JavaScript and CSS. Each is the same for every user:
  - `index.html`, the page of the app. The app asks GET /me who the user is when it starts.
  - `login.html`, the login page. Its script asks GET /login/options what to show.
  - `404.html`, for a page that does not exist. app/core/errors.py sends it, with the status 404.
- `assets/`: the JavaScript and CSS, with a hash of their contents in their names (`index-B0MUkABj.js`).
- files with fixed names: `images/` and `favicon.ico`.

Two kinds of route serve them:

- `public_file`, `GET /public/{path}`: any file of the build, as it is. This is what the pages' tags, and the images in
  them, ask for.
- A page route for each address in `PAGES`. Each route of the app (`/`, `/projects`, `/accessibility`, `/privacy`) is
  always `index.html`: the app is a single page app, and vue-router reads the address and shows the right view in the
  browser. `/projects` is not a file, but the browser asks the server for it when the user reloads the page or opens a
  link or bookmark to it, so the server must answer with the page. `/login` is `login.html`.

How long the browser may keep each, without asking the server again:

- A page: `no-cache`. The browser may keep it, but must ask each time whether it has changed (a 304 if not, thanks to
  the ETag). The page names the hashed files of one build. A page kept from before a deploy would ask for files that a
  new deploy no longer has, and the app would not start.
- `assets/`: a year, and not even on a reload (`immutable`). A new build gives a changed file a new name, so a kept
  file is never out of date.
- The files with fixed names: no Cache-Control. The browser decides, and sees a new file when it next asks.

None of this needs a user, so nothing here asks who the user is.
"""

from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Request, Response
from fastapi.responses import PlainTextResponse
from starlette.staticfiles import StaticFiles

from app.core.config import Settings, SettingsDep

router = APIRouter(tags=["pages"], include_in_schema=False)

# vue-router's routes (frontend/src/app/router.ts). Add a route there, add it here
APP_PAGES = ["/", "/projects", "/accessibility", "/privacy"]
# The page of the build that each address gets. frontend/vite.config.ts has the same list for the dev server
PAGES = {**dict.fromkeys(APP_PAGES, "index.html"), "/login": "login.html"}
PAGE_CACHE_CONTROL = "no-cache"
HASHED_ASSET_CACHE_CONTROL = "public, max-age=31536000, immutable"


@lru_cache
def _files(directory: str) -> StaticFiles:
    # StaticFiles answers a conditional request (If-None-Match) with a 304 and a HEAD with no body, and does not serve a
    # file outside the folder. It is made at the first request, and in development the build may not exist yet:
    # `check_dir=False` stops it failing (a 500) when the folder is missing, so the request gets a 404 instead.
    return StaticFiles(directory=directory, check_dir=False)


@router.api_route("/public/{path:path}", methods=["GET", "HEAD"])
async def public_file(path: str, request: Request, settings: SettingsDep) -> Response:
    """A file of the build: the JavaScript and CSS the page loads, images, the favicon."""
    response = await _files(settings.static_dir).get_response(path, request.scope)
    if path.startswith("assets/"):
        response.headers["Cache-Control"] = HASHED_ASSET_CACHE_CONTROL
    return response


async def built_page(name: str, request: Request, settings: Settings) -> Response:
    """A page of the build (see the top of this file)."""
    if not (Path(settings.static_dir) / name).is_file():
        # Only in development, before the first build: a deployed image has the built files
        return PlainTextResponse(
            "The front end has not been built. Use the Vite dev server (http://localhost:5173, from `./dev up`), "
            "or run `./dev build`.",
            status_code=503,
        )
    response = await _files(settings.static_dir).get_response(name, request.scope)
    response.headers["Cache-Control"] = PAGE_CACHE_CONTROL
    return response


def _page_route(name: str):
    async def page(request: Request, settings: SettingsDep) -> Response:
        return await built_page(name, request, settings)

    return page


for path, page_name in PAGES.items():
    router.add_api_route(path, _page_route(page_name), methods=["GET", "HEAD"])
