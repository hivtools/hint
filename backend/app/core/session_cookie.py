"""The `hint_session` cookie, which carries the id of the browser's session. The rules of sessions are in
app/services/web_sessions_service.py: this reads the cookie, asks that service, and sets the cookie.
"""

from datetime import datetime, timedelta
from typing import Annotated

from fastapi import Depends, Request, Response

from app.core.config import Settings, SettingsDep
from app.db.web_session_repository import WebSessionRepository, get_web_session_repository
from app.services.web_sessions_service import WebSession, WebSessionsService
from app.utils import clock

COOKIE_NAME = "hint_session"


def get_web_sessions_service(
    repository: Annotated[WebSessionRepository, Depends(get_web_session_repository)], settings: SettingsDep
) -> WebSessionsService:
    return WebSessionsService(repository, settings.session_encryption_keys)


Sessions = Annotated[WebSessionsService, Depends(get_web_sessions_service)]


async def current_web_session(
    request: Request, response: Response, sessions: Sessions, settings: SettingsDep
) -> WebSession | None:
    """The live session of the request, or None. The request uses it, so it is extended. FastAPI runs this once for
    each request, however many dependencies use it."""
    session_id = request.cookies.get(COOKIE_NAME)
    if not session_id:
        return None
    now = clock.utc_now()
    session = await sessions.find(session_id, now)
    if session is None:
        return None
    extended = await sessions.extend(session, now)
    if extended is None:
        return session
    if not extended.is_guest:
        # The browser keeps the cookie until the session expires. A guest's cookie has no Max-Age, so there is
        # nothing to send again
        set_session_cookie(response, settings, session_id, extended, now)
    return extended


CurrentWebSession = Annotated[WebSession | None, Depends(current_web_session)]


def set_session_cookie(
    response: Response, settings: Settings, session_id: str, session: WebSession, now: datetime
) -> None:
    """A logged in user's cookie stays when the browser closes, until the session expires. A guest's has no Max-Age,
    so the browser forgets it when it closes."""
    max_age = None if session.is_guest else session.session_max_age(now)
    set_cookie(response, settings, COOKIE_NAME, session_id, max_age=max_age)


def delete_session_cookie(response: Response, settings: Settings) -> None:
    delete_cookie(response, settings, COOKIE_NAME)


def set_cookie(response: Response, settings: Settings, name: str, value: str, *, max_age: timedelta | None) -> None:
    """Sets one of the login's cookies (the session, and the state of a login with Auth0). HttpOnly: no script can read
    it. SameSite=Lax: the browser still sends it on the redirect back from Auth0, a top-level GET from another site.
    Secure on https. `max_age` None: the browser forgets it when it closes."""
    response.set_cookie(
        name,
        value,
        max_age=max(0, int(max_age.total_seconds())) if max_age is not None else None,
        path="/",
        secure=settings.secure_cookies,
        httponly=True,
        samesite="lax",
    )


def delete_cookie(response: Response, settings: Settings, name: str) -> None:
    """Deletes a cookie that `set_cookie` set: the same attributes, or the browser keeps it."""
    response.delete_cookie(name, path="/", secure=settings.secure_cookies, httponly=True, samesite="lax")
