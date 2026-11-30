"""Who is using the app: the logins and guest visits, kept in Postgres (target design R6). docs/login-and-sessions.md
has diagrams of all of it.

The browser holds a cookie with a random session id (`secrets.token_urlsafe(32)`). The `web_session` table holds only the
SHA-256 of it, so a copy of the table cannot be used to log in. A login always makes a new id, so an id that someone had
before the login (for example one they set in the browser of another person) is of no use after it.

How long a session lasts:

- A logged in user gets a cookie that stays when the browser closes. The session ends 7 days after its last use
  (`USER_IDLE_TIMEOUT`), and 30 days after the login in any case (`MAX_SESSION_AGE`).
- A user who logged in with Auth0 has an access token, with which ADR is called as them. The session ends when Auth0
  says the token stops working (`expires_in`, 24 hours in our tenant), if that is sooner: they log in again, and get a
  new token. Auth0 usually still has its own session, so that is one click.
- A guest gets a cookie that the browser forgets when it closes, and the session ends 24 hours after its last use
  (`GUEST_IDLE_TIMEOUT`).
- `expires_at` is moved on only when the last move is more than 5 minutes old (`EXPIRY_REFRESH_INTERVAL`), so most
  requests do not write. Only then does a logged in user get a new `Set-Cookie`.
- Every read checks all of these in its query (`get_live_session`), so a row that is still in the table lets nobody in
  after its end.

The access token is kept encrypted (app/utils/token_encryption.py). A session whose token no key decrypts (the key
was removed) has ended too.

A visitor with no session, or a session that has ended, is the guest user. Nothing is written for them until they need a
row: a guest version (`POST /guest/version`).
"""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Annotated

import structlog
from fastapi import Depends, Request, Response

from app.clients.auth0_client import Auth0Token
from app.core.config import Settings, get_settings
from app.db.web_session_repository import WebSessionRepository, WebSessionRow, get_web_session_repository
from app.utils import clock
from app.utils.token_encryption import TokenEncryption

log = structlog.get_logger()

COOKIE_NAME = "hint_session"
USER_IDLE_TIMEOUT = timedelta(days=7)
GUEST_IDLE_TIMEOUT = timedelta(hours=24)
MAX_SESSION_AGE = timedelta(days=30)
EXPIRY_REFRESH_INTERVAL = timedelta(minutes=5)


def _hash(session_id: str) -> bytes:
    return hashlib.sha256(session_id.encode()).digest()


@dataclass(frozen=True)
class WebSession:
    """The session of a request, as the endpoints see it."""

    id_hash: bytes
    user_id: str | None
    # The Auth0 access token, decrypted. None for a guest and a dev login
    access_token: str | None
    guest_version_ids: frozenset[str]

    @property
    def is_guest(self) -> bool:
        return self.user_id is None

    @property
    def logged_in_with_auth0(self) -> bool:
        """A logout then ends their Auth0 session too."""
        return self.access_token is not None


@dataclass(frozen=True)
class _LiveSession:
    """A session that has not ended, with what keeping it alive needs: its row, and the id for the cookie."""

    session_id: str
    row: WebSessionRow
    session: WebSession


class WebSessions:
    """Reads the session of a request, and starts and ends sessions. It sets the cookie on the response it is given."""

    def __init__(self, session_repository: WebSessionRepository, settings: Settings):
        self.session_repository = session_repository
        self.settings = settings
        self._encryption = (
            TokenEncryption(settings.session_encryption_keys) if settings.session_encryption_keys else None
        )

    async def get_current(self, request: Request, response: Response) -> WebSession | None:
        """The live session of the request, or None. Using it keeps it alive."""
        now = clock.utc_now()
        live = await self._find_live(request.cookies.get(COOKIE_NAME), now)
        if live is None:
            return None
        await self._extend_if_due(live, response, now)
        return live.session

    async def _find_live(self, session_id: str | None, now: datetime) -> _LiveSession | None:
        """The session, or None if it has ended. It has ended if:

        - the request has no cookie;
        - no live row has its id: unknown, idle for too long, older than `MAX_SESSION_AGE`, or with an Auth0 token
          that has expired (`get_live_session` checks these in its query, so a row that has ended and is still in the
          table lets nobody in);
        - no key decrypts its access token (the key that encrypted it has been removed).
        """
        if not session_id:
            return None
        row = await self.session_repository.get_live_session(
            _hash(session_id), now=now, created_after=now - MAX_SESSION_AGE
        )
        if row is None:
            return None
        access_token = None
        if row.access_token is not None:
            access_token = self._decrypt(row.access_token)
            if access_token is None:
                # The user logs in again to get a new token
                log.warning("No key decrypts the access token of a session, so it has ended")
                return None
        session = WebSession(
            id_hash=row.id_hash,
            user_id=row.user_id,
            access_token=access_token,
            guest_version_ids=row.guest_version_ids,
        )
        return _LiveSession(session_id=session_id, row=row, session=session)

    async def _extend_if_due(self, live: _LiveSession, response: Response, now: datetime) -> None:
        """Moves the idle end of the session on, if it was last moved more than `EXPIRY_REFRESH_INTERVAL` ago."""
        idle_timeout = _idle_timeout(live.session)
        last_extended_at = live.row.expires_at - idle_timeout
        if last_extended_at >= now - EXPIRY_REFRESH_INTERVAL:
            return
        await self.session_repository.extend_session(live.row.id_hash, now + idle_timeout)
        if not live.session.is_guest:
            # The cookie lasts as long as the session can: no longer than its end, however often it is used
            end = _latest_end(live.row.created_at, live.row.access_token_expires_at)
            self._set_session_cookie(response, live.session_id, max_age=min(idle_timeout, end - now))

    async def start_guest(self, response: Response) -> WebSession:
        """A new session for a visitor who has not logged in."""
        return await self._start(response, user_id=None, token=None)

    async def log_in(
        self, response: Response, old: WebSession | None, user_id: str, token: Auth0Token | None
    ) -> WebSession:
        """A new session for `user_id`, with a new id. The session they had before (as a guest, or as someone else) ends:
        its row is deleted, with the guest versions it listed."""
        if old is not None:
            await self.session_repository.delete_session(old.id_hash)
        return await self._start(response, user_id=user_id, token=token)

    async def log_out(self, response: Response, session: WebSession | None) -> None:
        if session is not None:
            await self.session_repository.delete_session(session.id_hash)
        delete_cookie(response, self.settings, COOKIE_NAME)

    async def add_guest_version(self, session: WebSession, version_id: str) -> None:
        """`version_id` is now one of the guest's versions (POST /guest/version)."""
        await self.session_repository.add_guest_version(session.id_hash, version_id)

    async def _start(self, response: Response, user_id: str | None, token: Auth0Token | None) -> WebSession:
        session_id = secrets.token_urlsafe(32)
        now = clock.utc_now()
        id_hash = _hash(session_id)
        session = WebSession(
            id_hash=id_hash,
            user_id=user_id,
            access_token=token.access_token if token else None,
            guest_version_ids=frozenset(),
        )
        idle_timeout = _idle_timeout(session)
        await self.session_repository.create_session(
            id_hash,
            user_id=user_id,
            access_token=self._encrypt(token.access_token) if token else None,
            access_token_expires_at=token.expires_at if token else None,
            created_at=now,
            expires_at=now + idle_timeout,
        )
        if session.is_guest:
            # A cookie the browser forgets when it closes
            self._set_session_cookie(response, session_id, max_age=None)
        else:
            end = _latest_end(now, token.expires_at if token else None)
            self._set_session_cookie(response, session_id, max_age=min(idle_timeout, end - now))
        return session

    def _encrypt(self, token: str) -> str:
        if self._encryption is None:
            # The settings refuse Auth0 without keys, so only a misconfigured test gets here
            message = "HINT_SESSION_ENCRYPTION_KEYS is not set, so an access token cannot be kept"
            raise RuntimeError(message)
        return self._encryption.encrypt(token)

    def _decrypt(self, token: str) -> str | None:
        """None if no key decrypts it (or there are no keys)."""
        return self._encryption.decrypt(token) if self._encryption else None

    def _set_session_cookie(self, response: Response, session_id: str, *, max_age: timedelta | None) -> None:
        set_cookie(response, self.settings, COOKIE_NAME, session_id, max_age=max_age)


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


def _idle_timeout(session: WebSession) -> timedelta:
    return GUEST_IDLE_TIMEOUT if session.is_guest else USER_IDLE_TIMEOUT


def _latest_end(created_at: datetime, access_token_expires_at: datetime | None) -> datetime:
    """When the session ends, however often it is used: 30 days after the login, or when Auth0 says the access token
    stops working, if that is sooner. `get_live_session` checks the same in its query."""
    end = created_at + MAX_SESSION_AGE
    if access_token_expires_at is not None:
        end = min(end, access_token_expires_at)
    return end


def get_web_sessions(
    session_repository: Annotated[WebSessionRepository, Depends(get_web_session_repository)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> WebSessions:
    return WebSessions(session_repository, settings)


Sessions = Annotated[WebSessions, Depends(get_web_sessions)]


async def current_web_session(request: Request, response: Response, sessions: Sessions) -> WebSession | None:
    """The session of the request (see `WebSessions.get_current`). FastAPI runs it once for each request, however many
    dependencies use it."""
    return await sessions.get_current(request, response)


CurrentWebSession = Annotated[WebSession | None, Depends(current_web_session)]
