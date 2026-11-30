"""Logging in with Auth0, from start to finish. docs/login-and-sessions.md has diagrams of the flow.

1. `start`: a new `state` and PKCE code verifier, kept in a cookie of their own, and a redirect to Auth0.
2. The user logs in at Auth0, which sends the browser back to the callback with a `code` and the `state`.
3. `finish`: the callback's `state` must be the cookie's. The code (and the verifier) are swapped for an access token,
   Auth0 says who the user is, and a new session starts for them (app/services/web_sessions.py).

The login cookie is not the session: nothing is written to the database for a login that is never finished. A new login
replaces the cookie of an earlier one, so only the latest can come back.

The `state` stops "login CSRF": someone who logs in to Auth0 as themselves, keeps the callback address with their
`code`, and gets someone else's browser to open it. Without the check, that browser would be logged in as them, and its
user would put their data in someone else's account. This API checks it (`_started_login`).

The code verifier (PKCE) means a code is no use to someone who steals it on its way back (in a log, in the browser's
history): Auth0 swaps it only with the verifier, and only the browser that started the login has that, in its cookie.
Auth0 checks it, at its token endpoint.

The Auth0 protocol itself (the addresses, authlib, Auth0's errors) is in app/clients/auth0_client.py.
"""

import secrets
from dataclasses import dataclass
from datetime import timedelta
from typing import Annotated

import structlog
from fastapi import Depends, Request, Response
from fastapi.responses import RedirectResponse

from app.clients.auth0_client import Auth0, Auth0Client
from app.core.config import Settings, get_settings
from app.core.errors import (
    HintError,
    InvalidEmailError,
    LoginCodeMissingError,
    LoginStateMismatchError,
    LoginStateMissingError,
    hint_error_response,
)
from app.db.user_repository import UserRepository, get_user_repository
from app.services.web_sessions import Sessions, WebSession, WebSessions, delete_cookie, set_cookie

log = structlog.get_logger()

# Long enough to log in at Auth0, or to make an account there
LOGIN_COOKIE_MAX_AGE = timedelta(minutes=15)


@dataclass(frozen=True)
class _StartedLogin:
    """What the login cookie holds: the login this browser started."""

    state: str
    code_verifier: str


class Auth0LoginService:
    def __init__(self, auth0: Auth0Client, sessions: WebSessions, users: UserRepository, settings: Settings):
        self.auth0 = auth0
        self.sessions = sessions
        self.users = users
        self.settings = settings

    @property
    def cookie_name(self) -> str:
        """On https, the `__Host-` prefix makes the browser refuse the cookie unless this site set it, with `Secure`, for
        `/` and no `Domain`: another site under the same domain cannot set it. The dev stack is on http, which cannot
        have the prefix."""
        return "__Host-hint_login" if self.settings.secure_cookies else "hint_login"

    def start(self, *, sign_up: bool) -> Response:
        """Sends the browser to Auth0 to log in (or, with `sign_up`, to make an account)."""
        start = self.auth0.start_login(sign_up=sign_up)
        response = RedirectResponse(start.url, status_code=303)
        # authlib's tokens have no ".", so the two can share one cookie
        value = f"{start.state}.{start.code_verifier}"
        set_cookie(response, self.settings, self.cookie_name, value, max_age=LOGIN_COOKIE_MAX_AGE)
        return response

    async def finish(
        self, request: Request, old_session: WebSession | None, *, state: str | None, code: str | None
    ) -> Response:
        """The callback: logs the user in and sends the browser to the app's start page, `/`.

        - No state, or not the cookie's: a 400 (raised). The cookie stays: this may be someone else's callback, and the
          user's own login can still come back.
        - The right state, then a failure (no code, Auth0 gives no token or no user, no email): the login that the
          cookie was for has come back, and failed. It cannot be finished, so the cookie goes, with the error.
        - The right state, and it works: the cookie goes, and the user has a new session.
        """
        started = self._started_login(request, state)
        try:
            response = await self._log_in(old_session, code, started.code_verifier)
        except HintError as e:
            response = hint_error_response(e, request.headers.get("accept-language"))
        delete_cookie(response, self.settings, self.cookie_name)
        return response

    def logout_url(self, session: WebSession | None) -> str:
        """Where the browser goes after a logout. A user who logged in with Auth0 is logged out of Auth0 too, or Auth0
        would log them straight back in. Auth0 then sends the browser to the login page."""
        if session is not None and session.logged_in_with_auth0 and self.settings.auth0_configured:
            return self.auth0.get_logout_url()
        return "/login"

    def _started_login(self, request: Request, state: str | None) -> _StartedLogin:
        if not state:
            raise LoginStateMissingError
        started_state, _, code_verifier = request.cookies.get(self.cookie_name, "").partition(".")
        # Compared as bytes: compare_digest refuses a str that is not ASCII, and the query can have anything in it
        if not started_state or not code_verifier or not secrets.compare_digest(started_state.encode(), state.encode()):
            raise LoginStateMismatchError
        return _StartedLogin(state=started_state, code_verifier=code_verifier)

    async def _log_in(self, old_session: WebSession | None, code: str | None, code_verifier: str) -> Response:
        if not code:
            # The user said no at Auth0
            raise LoginCodeMissingError
        # Auth0Error, if Auth0 gives no token or no user, is an unexpected error (500): the user can only try again
        token = await self.auth0.get_access_token(code, code_verifier)
        email = await self.auth0.get_email(token.access_token)
        if not email or "@" not in email:
            raise InvalidEmailError
        user_id = await self.users.find_or_add_user(email)
        response = RedirectResponse("/", status_code=302)
        await self.sessions.log_in(response, old_session, user_id, token)
        log.info("Logged in with Auth0")
        return response


def get_auth0_login_service(
    auth0: Auth0,
    sessions: Sessions,
    users: Annotated[UserRepository, Depends(get_user_repository)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> Auth0LoginService:
    return Auth0LoginService(auth0, sessions, users, settings)


Auth0Login = Annotated[Auth0LoginService, Depends(get_auth0_login_service)]
