"""The steps of a login with Auth0. docs/login-and-sessions.md has diagrams of the flow. Everything HTTP about it (the
redirects, where the browser keeps the started login, the new session) is in app/routers/login.py.

1. `start`: a new `state` and PKCE code verifier, which the browser keeps until it comes back, and where to send it.
2. The user logs in at Auth0, which sends the browser back to the callback with a `code` and the `state`.
3. `check_state`: the callback's `state` must be the one this browser started with.
4. `finish`: the code (and the verifier) are swapped for an access token, and Auth0 says who the user is.

The `state` stops "login CSRF": someone who logs in to Auth0 as themselves, keeps the callback address with their
`code`, and gets someone else's browser to open it. Without the check, that browser would be logged in as them, and its
user would put their data in someone else's account.

The code verifier (PKCE) means a code is no use to someone who steals it on its way back (in a log, in the browser's
history): Auth0 swaps it only with the verifier, and only the browser that started the login has that. Auth0 checks
it, at its token endpoint.

The Auth0 protocol itself (the addresses, authlib, Auth0's errors) is in app/clients/auth0_client.py.
"""

import secrets
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends

from app.clients.auth0_client import Auth0, Auth0Client, Auth0Token
from app.core.config import Settings, SettingsDep
from app.core.errors import InvalidEmailError, LoginCodeMissingError, LoginStateMismatchError, LoginStateMissingError
from app.services.web_sessions_service import WebSession


@dataclass(frozen=True)
class StartedLogin:
    """A login that this browser started: what it keeps until Auth0 sends it back."""

    state: str
    code_verifier: str

    @property
    def remembered(self) -> str:
        """The two as one value, for the browser to keep. authlib's tokens have no ".", so they can share it."""
        return f"{self.state}.{self.code_verifier}"


@dataclass(frozen=True)
class Auth0Login:
    """A finished login: who the user is, and their access token, to call ADR as them."""

    email: str
    token: Auth0Token


class Auth0LoginService:
    def __init__(self, auth0: Auth0Client, settings: Settings):
        self.auth0 = auth0
        self.settings = settings

    def start(self, *, sign_up: bool) -> tuple[str, StartedLogin]:
        """Where to send the browser to log in (or, with `sign_up`, to make an account), and the login it started."""
        start = self.auth0.start_login(sign_up=sign_up)
        return start.url, StartedLogin(state=start.state, code_verifier=start.code_verifier)

    def check_state(self, remembered: str | None, state: str | None) -> StartedLogin:
        """The login that the callback finishes, if its `state` is the one this browser started with (`remembered`, as
        `StartedLogin.remembered` made it). No state, or not that one, is an error (400)."""
        if not state:
            raise LoginStateMissingError
        started_state, _, code_verifier = (remembered or "").partition(".")
        # Compared as bytes: compare_digest refuses a str that is not ASCII, and the query can have anything in it
        if not started_state or not code_verifier or not secrets.compare_digest(started_state.encode(), state.encode()):
            raise LoginStateMismatchError
        return StartedLogin(state=started_state, code_verifier=code_verifier)

    async def finish(self, started: StartedLogin, code: str | None) -> Auth0Login:
        """Swaps the code for an access token, and asks Auth0 who the user is."""
        if not code:
            # The user said no at Auth0
            raise LoginCodeMissingError
        # Auth0Error, if Auth0 gives no token or no user, is an unexpected error (500): the user can only try again
        token = await self.auth0.get_access_token(code, started.code_verifier)
        email = await self.auth0.get_email(token.access_token)
        if email is None:
            # Not an email is refused when the user is looked up
            raise InvalidEmailError
        return Auth0Login(email=email, token=token)

    def logout_url(self, session: WebSession | None) -> str:
        """Where the browser goes after a logout. A user who logged in with Auth0 is logged out of Auth0 too, or Auth0
        would log them straight back in. Auth0 then sends the browser to the login page."""
        if session is not None and session.logged_in_with_auth0 and self.settings.auth0_configured:
            return self.auth0.get_logout_url()
        return "/login"


def get_auth0_login_service(auth0: Auth0, settings: SettingsDep) -> Auth0LoginService:
    return Auth0LoginService(auth0, settings)


Auth0LoginDep = Annotated[Auth0LoginService, Depends(get_auth0_login_service)]
