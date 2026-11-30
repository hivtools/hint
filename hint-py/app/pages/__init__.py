"""The server's own HTML pages: hand-written, and part of this package (the Vue app's page is the front-end build, served
by app/routers/front_end.py)."""

from pathlib import Path

PAGES_DIR = Path(__file__).parent
LOGIN_PAGE = PAGES_DIR / "login.html"
