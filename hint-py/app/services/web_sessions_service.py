"""Who is using the app: the logins and guest visits, kept in Postgres (target design R6). docs/login-and-sessions.md
has diagrams of all of it.

This module holds every rule about a session: how long it lasts, its id, and how the access token is kept. It knows
nothing of HTTP. The tests start sessions through it too.

A session is known by a random id (`secrets.token_urlsafe(32)`), which the client holds. The `web_session` table holds
only the SHA-256 of it, so a copy of the table cannot be used to log in. A login always makes a new id, so an id that
someone had before the login is of no use after it.

How long a session lasts:

- A logged in user's session lasts 7 days after its last use (`USER_IDLE_TIMEOUT`), and 30 days after the login at most
  (`MAX_SESSION_AGE`).
- A user who logged in with Auth0 has an access token, with which ADR is called as them. Their session lasts no longer
  than Auth0 says the token works (`expires_in`, 24 hours in our tenant): they log in again, and get a new token. Auth0
  usually still has its own session, so that is one click.
- A guest's session lasts 24 hours after its last use (`GUEST_IDLE_TIMEOUT`).

The session expires at `expires_at`. The query that reads a session only compares it with the time, so the database
never gives back a session that has expired. `extend` moves it on when a request uses the session.

The access token is kept encrypted (app/utils/token_encryption.py). A session whose token no key decrypts (the key
was removed) has ended too.

A visitor with no session, or a session that has ended, is the guest user. Nothing is written for them until they need a
row: a guest version (`POST /guest/version`).
"""

import hashlib
import secrets
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

import structlog
from pydantic import SecretStr

from app.db.user_repository import GUEST_USER
from app.db.web_session_repository import WebSessionRepository, WebSessionRow
from app.utils.token_encryption import TokenEncryption

log = structlog.get_logger()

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
    # GUEST_USER for a guest
    user_id: str
    # The Auth0 access token, decrypted. None for a guest and a dev login
    access_token: str | None
    access_token_expires_at: datetime | None
    guest_version_ids: frozenset[str]
    created_at: datetime
    expires_at: datetime

    @property
    def is_guest(self) -> bool:
        return self.user_id == GUEST_USER

    @property
    def logged_in_with_auth0(self) -> bool:
        """A logout then ends their Auth0 session too."""
        return self.access_token is not None

    def session_max_age(self, now: datetime) -> timedelta:
        """How long is left until the session expires."""
        return self.expires_at - now


class WebSessionsService:
    """Starts, finds, extends and ends sessions."""

    def __init__(self, repository: WebSessionRepository, encryption_keys: list[SecretStr]):
        self.repository = repository
        self._encryption = TokenEncryption(encryption_keys) if encryption_keys else None

    async def start(
        self,
        user_id: str,
        now: datetime,
        *,
        access_token: str | None = None,
        access_token_expires_at: datetime | None = None,
    ) -> tuple[str, WebSession]:
        """A new session for `user_id` (GUEST_USER for a guest). It gives the new session id, for the client to hold,
        and the session."""
        session_id = secrets.token_urlsafe(32)
        session = WebSession(
            id_hash=_hash(session_id),
            user_id=user_id,
            access_token=access_token,
            access_token_expires_at=access_token_expires_at,
            guest_version_ids=frozenset(),
            created_at=now,
            expires_at=_expires_at(user_id, now, access_token_expires_at, now),
        )
        await self.repository.create_session(
            session.id_hash,
            # The table has no user for a guest
            user_id=None if session.is_guest else user_id,
            access_token=self._encrypt(access_token) if access_token is not None else None,
            access_token_expires_at=access_token_expires_at,
            created_at=now,
            expires_at=session.expires_at,
        )
        return session_id, session

    async def find(self, session_id: str, now: datetime) -> WebSession | None:
        """The session, or None if there is none or it has expired at `now`. It has ended too if no key decrypts its
        access token (the key that encrypted it has been removed)."""
        row = await self.repository.get_live_session(_hash(session_id), now)
        if row is None:
            return None
        session = self._session_of(row)
        if row.access_token is not None and session.access_token is None:
            # The user logs in again to get a new token
            log.warning("No key decrypts the access token of a session, so it has ended")
            return None
        return session

    async def extend(self, session: WebSession, now: datetime) -> WebSession | None:
        """A request used the session at `now`: moves `expires_at` on. It is written only when it moves more than
        `EXPIRY_REFRESH_INTERVAL`, so most requests do not write, and once the session has reached its 30 days or the
        token's expiry nothing is written at all. It gives the session as it is now, or None if nothing was written."""
        expires_at = _expires_at(session.user_id, session.created_at, session.access_token_expires_at, now)
        if expires_at - session.expires_at <= EXPIRY_REFRESH_INTERVAL:
            return None
        await self.repository.extend_session(session.id_hash, expires_at)
        return replace(session, expires_at=expires_at)

    async def log_in(
        self,
        old: WebSession | None,
        user_id: str,
        now: datetime,
        *,
        access_token: str | None = None,
        access_token_expires_at: datetime | None = None,
    ) -> tuple[str, WebSession]:
        """`start`, after ending the session the client had before (as a guest, or as someone else): its row is
        deleted, with the guest versions it listed."""
        if old is not None:
            await self.end(old)
        return await self.start(
            user_id, now, access_token=access_token, access_token_expires_at=access_token_expires_at
        )

    async def end(self, session: WebSession) -> None:
        await self.repository.delete_session(session.id_hash)

    async def add_guest_version(self, session: WebSession, version_id: str) -> None:
        """`version_id` is now one of the guest's versions (POST /guest/version)."""
        await self.repository.add_guest_version(session.id_hash, version_id)

    def _session_of(self, row: WebSessionRow) -> WebSession:
        return WebSession(
            id_hash=row.id_hash,
            user_id=row.user_id if row.user_id is not None else GUEST_USER,
            access_token=self._decrypt(row.access_token) if row.access_token is not None else None,
            access_token_expires_at=row.access_token_expires_at,
            guest_version_ids=row.guest_version_ids,
            created_at=row.created_at,
            expires_at=row.expires_at,
        )

    def _encrypt(self, token: str) -> str:
        if self._encryption is None:
            # The settings refuse Auth0 without keys, so only a misconfigured test gets here
            message = "HINT_SESSION_ENCRYPTION_KEYS is not set, so an access token cannot be kept"
            raise RuntimeError(message)
        return self._encryption.encrypt(token)

    def _decrypt(self, token: str) -> str | None:
        """None if no key decrypts it (or there are no keys)."""
        return self._encryption.decrypt(token) if self._encryption else None


def _expires_at(
    user_id: str, created_at: datetime, access_token_expires_at: datetime | None, now: datetime
) -> datetime:
    """When a session used at `now` expires: after the idle timeout, but no later than 30 days after it was made, or
    than the access token's expiry."""
    idle_timeout = GUEST_IDLE_TIMEOUT if user_id == GUEST_USER else USER_IDLE_TIMEOUT
    expires_at = min(now + idle_timeout, created_at + MAX_SESSION_AGE)
    if access_token_expires_at is not None:
        expires_at = min(expires_at, access_token_expires_at)
    return expires_at
