"""The server's own HTML pages: hand-written, and part of this package (the Vue app's page is the front-end build, served
by app/routers/front_end.py).

The pages use the CSS that the front-end build writes to `css/app.css`, a fixed name. A file with a fixed name can be
kept by the browser, and used without asking the server again, for as long as the browser thinks fit (it was sent with
no Cache-Control, by the Kotlin app as well). After a deploy a page would then show the new markup with the old styles.
So `page_html` adds a version to the link, `app.css?v=<hash of the file>`: when the CSS changes, so does its address,
and no copy kept before is used.
"""

import hashlib
from functools import lru_cache
from pathlib import Path

PAGES_DIR = Path(__file__).parent
LOGIN_PAGE = PAGES_DIR / "login.html"
# What a browser gets for a page that does not exist (app/core/errors.py)
NOT_FOUND_PAGE = PAGES_DIR / "404.html"

CSS_LINK = "/public/css/app.css"


def page_html(page: Path, static_dir: str) -> str:
    """The page, with the link to the CSS made to change when the CSS does. Before the first build (in development)
    there is no CSS, and the link stays as it is."""
    html = _read(page)
    css = Path(static_dir) / "css" / "app.css"
    try:
        modified = css.stat().st_mtime_ns
    except FileNotFoundError:
        return html
    return html.replace(f'"{CSS_LINK}"', f'"{CSS_LINK}?v={_version(css, modified)}"')


@lru_cache
def _read(page: Path) -> str:
    return page.read_text()


@lru_cache
def _version(css: Path, _modified: int) -> str:
    """The first characters of the hash of the file. A new build changes the time it was modified, so the hash is made
    again then, and not at each request."""
    return hashlib.sha256(css.read_bytes()).hexdigest()[:12]
