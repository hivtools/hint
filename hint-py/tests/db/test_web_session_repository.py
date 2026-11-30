"""The queries of the sessions. Every rule about how long a session lasts is in the query that reads it, so that a row
that has ended and is still in the table lets nobody in."""

from datetime import UTC, datetime, timedelta

import pytest

from app.db.version_repository import VersionRepository
from app.db.web_session_repository import WebSessionRepository

NOW = datetime(2026, 11, 1, 9, 0, tzinfo=UTC)
ID = b"a session"


@pytest.fixture
def sessions(session) -> WebSessionRepository:
    return WebSessionRepository(session)


async def live(sessions: WebSessionRepository, *, now: datetime = NOW, max_age: timedelta = timedelta(days=30)):
    return await sessions.get_live_session(ID, now=now, created_after=now - max_age)


async def test_a_live_session_is_found(sessions):
    await sessions.create_session(ID, user_id="u@example.com", created_at=NOW, expires_at=NOW + timedelta(days=7))

    row = await live(sessions)

    assert row is not None
    assert row.user_id == "u@example.com"
    assert row.expires_at == NOW + timedelta(days=7)
    assert row.guest_version_ids == frozenset()


async def test_an_unknown_id_is_not_found(sessions):
    assert await live(sessions) is None


async def test_a_session_idle_past_its_expiry_is_not_found(sessions):
    await sessions.create_session(ID, user_id=None, created_at=NOW, expires_at=NOW + timedelta(hours=24))

    assert await live(sessions, now=NOW + timedelta(hours=23)) is not None
    assert await live(sessions, now=NOW + timedelta(hours=24)) is None


async def test_a_session_made_before_the_oldest_allowed_is_not_found(sessions):
    # Used all the time, so never idle: its age ends it
    await sessions.create_session(ID, user_id="u@example.com", created_at=NOW, expires_at=NOW + timedelta(days=60))

    assert await live(sessions, now=NOW + timedelta(days=29)) is not None
    assert await live(sessions, now=NOW + timedelta(days=30)) is None


async def test_a_session_whose_token_has_expired_is_not_found(sessions):
    await sessions.create_session(
        ID,
        user_id="u@example.com",
        created_at=NOW,
        expires_at=NOW + timedelta(days=7),
        access_token="encrypted",  # noqa: S106 (made up)
        access_token_expires_at=NOW + timedelta(hours=24),
    )

    assert await live(sessions, now=NOW + timedelta(hours=23)) is not None
    assert await live(sessions, now=NOW + timedelta(hours=24)) is None


async def test_extending_a_session_moves_its_expiry(sessions):
    await sessions.create_session(ID, user_id=None, created_at=NOW, expires_at=NOW + timedelta(hours=24))

    await sessions.extend_session(ID, NOW + timedelta(hours=48))

    assert await live(sessions, now=NOW + timedelta(hours=47)) is not None


async def test_a_guest_session_lists_its_versions_and_deleting_it_deletes_them(sessions, session):
    await sessions.create_session(ID, user_id=None, created_at=NOW, expires_at=NOW + timedelta(hours=24))
    await VersionRepository(session).save_version("g1", None)
    await VersionRepository(session).save_version("g2", None)
    await sessions.add_guest_version(ID, "g1")
    await sessions.add_guest_version(ID, "g2")

    assert (await live(sessions)).guest_version_ids == frozenset({"g1", "g2"})

    await sessions.delete_session(ID)
    assert await live(sessions) is None
    await sessions.create_session(ID, user_id=None, created_at=NOW, expires_at=NOW + timedelta(hours=24))
    assert (await live(sessions)).guest_version_ids == frozenset()
