"""Logging in and out. docs/login-and-sessions.md has diagrams of the flows.

- `GET /login`: the login page, a static file (app/pages/login.html). It asks `GET /login/options` what to show:
  deployed, the Auth0 (single sign-on) button; in development, one button for each user in `HINT_DEV_USERS` instead
  (`POST /dev-login`). There is no password login (D11).
- `GET /oauth2` and `GET /register` start a login (or sign up) with Auth0, and `GET /callback/oauth2Client` is where
  Auth0 sends the browser back. The flow is in app/services/auth0_login_service.py.
- `GET /logout` ends the session, and the user's Auth0 session too if they logged in with it.

A login always starts a new session with a new id (app/services/web_sessions.py), and the session the browser had before
ends. After a login the browser always goes to the app's start page, `/`.
"""

from typing import Annotated

from fastapi import APIRouter, Form, Request, Response
from fastapi.responses import FileResponse, RedirectResponse

from app.core import schemas
from app.core.config import SettingsDep
from app.core.dependencies import Users
from app.core.errors import InvalidEmailError
from app.pages import LOGIN_PAGE
from app.services.auth0_login_service import Auth0Login
from app.services.web_sessions import CurrentWebSession, Sessions

router = APIRouter(tags=["login"], include_in_schema=False)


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
async def oauth2(auth0_login: Auth0Login, settings: SettingsDep) -> Response:
    if not settings.auth0_configured:
        # The dev stack: there is no Auth0 to send the browser to
        return Response(status_code=404)
    return auth0_login.start(sign_up=False)


@router.get("/register")
async def register(auth0_login: Auth0Login, settings: SettingsDep) -> Response:
    if not settings.auth0_configured:
        return Response(status_code=404)
    return auth0_login.start(sign_up=True)


@router.get("/callback/oauth2Client")
async def auth0_callback(
    request: Request,
    auth0_login: Auth0Login,
    session: CurrentWebSession,
    state: str | None = None,
    code: str | None = None,
) -> Response:
    return await auth0_login.finish(request, session, state=state, code=code)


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
    user_id = await users.find_or_add_user(user)
    response = RedirectResponse("/", status_code=303)
    await sessions.log_in(response, session, user_id, token=None)
    return response


@router.get("/logout")
async def logout(sessions: Sessions, session: CurrentWebSession, auth0_login: Auth0Login) -> Response:
    response = RedirectResponse(auth0_login.logout_url(session), status_code=302)
    await sessions.log_out(response, session)
    return response
