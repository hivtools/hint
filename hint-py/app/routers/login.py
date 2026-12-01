"""Logging in and out: everything the browser sees of it. docs/login-and-sessions.md has diagrams of the flows.

- `GET /login`: the login page, a static file (app/pages/login.html). It asks `GET /login/options` what to show:
  deployed, the Auth0 (single sign-on) button; in development, one button for each user in `HINT_DEV_USERS` instead
  (`POST /dev-login`). There is no password login (D11).
- `GET /oauth2` and `GET /register` start a login (or sign up) with Auth0, and `GET /callback/oauth2Client` is where
  Auth0 sends the browser back. The steps with Auth0 are in app/services/auth0_login_service.py.
- `GET /logout` ends the session, and the user's Auth0 session too if they logged in with it.

A login with Auth0 is remembered in a login cookie of its own until Auth0 sends the browser back. It is not the
session: nothing is written to the database for a login that is never finished. A new login replaces the cookie of an
earlier one, so only the latest can come back.

A login always starts a new session with a new id (app/services/web_sessions_service.py), and the session the browser
had before ends. After a login the browser always goes to the app's start page, `/`.
"""

from datetime import timedelta
from typing import Annotated

import structlog
from fastapi import APIRouter, Form, Request, Response
from fastapi.responses import FileResponse, RedirectResponse

from app.clients.auth0_client import Auth0Token
from app.core import schemas
from app.core.config import Settings, SettingsDep
from app.core.dependencies import Users
from app.core.errors import HintError, InvalidEmailError, hint_error_response
from app.core.session_cookie import (
    CurrentWebSession,
    Sessions,
    delete_cookie,
    delete_session_cookie,
    set_cookie,
    set_session_cookie,
)
from app.db.user_repository import UserRepository
from app.pages import LOGIN_PAGE
from app.services.auth0_login_service import Auth0LoginDep
from app.services.web_sessions_service import WebSession, WebSessionsService
from app.utils import clock

log = structlog.get_logger()

router = APIRouter(tags=["login"], include_in_schema=False)

# Long enough to log in at Auth0, or to make an account there
LOGIN_COOKIE_MAX_AGE = timedelta(minutes=15)


def _login_cookie(settings: Settings) -> str:
    """On https, the `__Host-` prefix makes the browser refuse the cookie unless this site set it, with `Secure`, for
    `/` and no `Domain`: another site under the same domain cannot set it. The dev stack is on http, which cannot have
    the prefix."""
    return "__Host-hint_login" if settings.secure_cookies else "hint_login"


@router.get("/login")
async def login_page() -> FileResponse:
    # The page is the same for everyone: what changes (the buttons, an error) it gets from GET /login/options and from
    # its own address. `no-cache`, as for the page of the app: a deploy that changes it is seen at once.
    return FileResponse(LOGIN_PAGE, media_type="text/html", headers={"Cache-Control": "no-cache"})


@router.get("/login/options")
async def login_options(settings: SettingsDep) -> schemas.SuccessResponse[schemas.LoginOptions]:
    return schemas.success(
        schemas.LoginOptions(
            title=settings.application_title, sso=settings.auth0_configured, dev_users=settings.dev_users
        )
    )


@router.get("/oauth2")
async def oauth2(auth0_login: Auth0LoginDep, settings: SettingsDep) -> Response:
    return _start_auth0_login(auth0_login, settings, sign_up=False)


@router.get("/register")
async def register(auth0_login: Auth0LoginDep, settings: SettingsDep) -> Response:
    return _start_auth0_login(auth0_login, settings, sign_up=True)


def _start_auth0_login(auth0_login: Auth0LoginDep, settings: Settings, *, sign_up: bool) -> Response:
    if not settings.auth0_configured:
        # The dev stack: there is no Auth0 to send the browser to
        return Response(status_code=404)
    url, started = auth0_login.start(sign_up=sign_up)
    response = RedirectResponse(url, status_code=303)
    set_cookie(response, settings, _login_cookie(settings), started.remembered, max_age=LOGIN_COOKIE_MAX_AGE)
    return response


@router.get("/callback/oauth2Client")
async def auth0_callback(
    request: Request,
    auth0_login: Auth0LoginDep,
    sessions: Sessions,
    users: Users,
    settings: SettingsDep,
    session: CurrentWebSession,
    state: str | None = None,
    code: str | None = None,
) -> Response:
    """Where Auth0 sends the browser back. No state, or not the login cookie's, is a 400 (raised), and the cookie stays:
    this may be someone else's callback, and the user's own login can still come back."""
    remembered = request.cookies.get(_login_cookie(settings))
    started = auth0_login.check_state(remembered, state)
    try:
        login = await auth0_login.finish(started, code)
        # 302: the callback is a GET, and the browser follows it with a GET
        response = await _log_in_and_go_home(
            sessions, users, settings, session, login.email, login.token, status_code=302
        )
        log.info("Logged in with Auth0")
    except HintError as e:
        response = hint_error_response(e, request.headers.get("accept-language"))
    # The login that the cookie was for has come back, whether it worked or not, so it cannot be finished again
    delete_cookie(response, settings, _login_cookie(settings))
    return response


@router.post("/dev-login")
async def dev_login(
    settings: SettingsDep, sessions: Sessions, users: Users, session: CurrentWebSession, user: Annotated[str, Form()]
) -> Response:
    """Development only: log in as one of `HINT_DEV_USERS`, with no password. It makes the user if they do not exist, as
    a first login with Auth0 does. Without HINT_DEV_USERS (as deployed) it answers 404, as if it were not there."""
    if user not in settings.dev_users:
        if not settings.dev_users:
            return Response(status_code=404)
        raise InvalidEmailError
    # 303, where the Auth0 callback has 302: this answers a POST, and 303 makes the browser follow it with a GET
    return await _log_in_and_go_home(sessions, users, settings, session, user, None, status_code=303)


@router.get("/logout")
async def logout(
    settings: SettingsDep, sessions: Sessions, session: CurrentWebSession, auth0_login: Auth0LoginDep
) -> Response:
    response = RedirectResponse(auth0_login.logout_url(session), status_code=302)
    if session is not None:
        await sessions.end(session)
    delete_session_cookie(response, settings)
    return response


async def _log_in_and_go_home(
    sessions: WebSessionsService,
    users: UserRepository,
    settings: Settings,
    old: WebSession | None,
    email: str,
    token: Auth0Token | None,
    *,
    status_code: int,
) -> Response:
    """The end of both logins: the user with this email (added at their first login) gets a new session, the session
    the browser had before ends, and the browser goes to `/`."""
    user_id = await users.find_or_add_user(email)
    now = clock.utc_now()
    session_id, session = await sessions.log_in(
        old,
        user_id,
        now,
        access_token=token.access_token if token else None,
        access_token_expires_at=token.expires_at if token else None,
    )
    response = RedirectResponse("/", status_code=status_code)
    set_session_cookie(response, settings, session_id, session, now)
    return response
