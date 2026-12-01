"""The rules of a session (app/services/web_sessions_service.py), through its own interface: each call is given the
time, so the tests say when each thing happens."""

from datetime import UTC, datetime, timedelta

import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr
from sqlalchemy import select

from app.db.models import WebSession as WebSessionModel
from app.db.user_repository import GUEST_USER
from app.db.version_repository import VersionRepository
from app.db.web_session_repository import WebSessionRepository
from app.services.web_sessions_service import WebSessionsService
from tests.support import ADR_TOKEN, SESSION_ENCRYPTION_KEY, USER

START = datetime(2026, 11, 1, 9, 0, tzinfo=UTC)
KEYS = [SecretStr(SESSION_ENCRYPTION_KEY)]


@pytest.fixture
def sessions(session) -> WebSessionsService:
    return WebSessionsService(WebSessionRepository(session), KEYS)


def at(**kwargs) -> datetime:
    return START + timedelta(**kwargs)


async def test_a_started_session_is_found_by_its_id(sessions):
    session_id, started = await sessions.start(USER, START)

    found = await sessions.find(session_id, at(minutes=1))

    assert found == started
    assert found.user_id == USER
    assert not found.is_guest


async def test_an_unknown_id_finds_nothing(sessions):
    assert await sessions.find("not a session", START) is None


async def test_the_table_has_only_the_hash_of_the_id_and_no_user_for_a_guest(sessions, session):
    session_id, _ = await sessions.start(GUEST_USER, START)

    [row] = (await session.scalars(select(WebSessionModel))).all()
    assert session_id.encode() not in row.id_hash
    assert row.user_id is None


async def test_a_guest_session_expires_24_hours_after_its_last_use(sessions):
    session_id, _ = await sessions.start(GUEST_USER, START)

    session = await sessions.find(session_id, at(hours=23))
    assert session is not None
    assert session.is_guest
    await sessions.extend(session, at(hours=23))

    assert await sessions.find(session_id, at(hours=46)) is not None
    assert await sessions.find(session_id, at(hours=47)) is None


async def test_a_user_session_expires_7_days_after_its_last_use(sessions):
    session_id, session = await sessions.start(USER, START)

    assert session.expires_at == at(days=7)
    assert await sessions.find(session_id, at(days=7) - timedelta(seconds=1)) is not None
    assert await sessions.find(session_id, at(days=7)) is None


async def test_a_user_session_expires_30_days_after_the_login_however_much_it_is_used(sessions):
    session_id, _ = await sessions.start(USER, START)

    for day in range(1, 30):
        session = await sessions.find(session_id, at(days=day))
        assert session is not None
        extended = await sessions.extend(session, at(days=day))
        if extended is not None:
            assert extended.expires_at <= at(days=30)
            assert extended.session_max_age(at(days=day)) <= at(days=30) - at(days=day)

    assert await sessions.find(session_id, at(days=30)) is None


async def test_a_session_expires_with_its_access_token_if_that_is_sooner(sessions):
    session_id, session = await sessions.start(
        USER, START, access_token=ADR_TOKEN, access_token_expires_at=at(hours=24)
    )
    assert session.logged_in_with_auth0
    assert session.expires_at == at(hours=24)

    found = await sessions.find(session_id, at(hours=23))
    assert found is not None
    assert found.access_token == ADR_TOKEN
    # It already expires with the token, so there is nothing to move
    assert await sessions.extend(found, at(hours=23)) is None

    assert await sessions.find(session_id, at(hours=24)) is None
    # The database itself does not give it back
    assert await sessions.repository.get_live_session(session.id_hash, at(hours=24)) is None


async def test_a_token_that_outlives_the_30_days_does_not_make_the_session_longer(sessions):
    session_id, _ = await sessions.start(USER, START, access_token=ADR_TOKEN, access_token_expires_at=at(days=60))

    for day in range(6, 30, 6):
        session = await sessions.find(session_id, at(days=day))
        assert session is not None
        await sessions.extend(session, at(days=day))

    assert await sessions.find(session_id, at(days=30)) is None


async def test_a_session_ends_when_no_key_decrypts_its_token(sessions, session):
    session_id, _ = await sessions.start(USER, START, access_token=ADR_TOKEN, access_token_expires_at=at(hours=24))

    # The key that encrypted it has been removed, and a new one put in its place
    new_keys = [SecretStr(Fernet.generate_key().decode())]
    assert await WebSessionsService(WebSessionRepository(session), new_keys).find(session_id, at(hours=1)) is None


async def test_a_session_is_still_found_while_its_old_key_is_kept(sessions, session):
    session_id, _ = await sessions.start(USER, START, access_token=ADR_TOKEN, access_token_expires_at=at(hours=24))

    rotated = [SecretStr(Fernet.generate_key().decode()), *KEYS]
    found = await WebSessionsService(WebSessionRepository(session), rotated).find(session_id, at(hours=1))
    assert found is not None
    assert found.access_token == ADR_TOKEN


async def test_extend_writes_only_when_it_moves_the_expiry_more_than_5_minutes(sessions):
    session_id, started = await sessions.start(USER, START)

    assert await sessions.extend(started, at(minutes=5)) is None

    extended = await sessions.extend(started, at(minutes=6))
    assert extended is not None
    assert extended.expires_at == at(minutes=6, days=7)
    assert (await sessions.find(session_id, at(minutes=7))) == extended


async def test_extend_near_the_30_days_stops_there_and_then_writes_nothing(sessions):
    session_id, started = await sessions.start(USER, START)

    extended = await sessions.extend(started, at(days=25))
    assert extended is not None
    assert extended.expires_at == at(days=30)

    assert await sessions.extend(extended, at(days=26)) is None
    found = await sessions.find(session_id, at(days=26))
    assert found is not None
    assert found.expires_at == at(days=30)


async def test_the_max_age_is_the_time_left_until_the_session_expires(sessions):
    _, session = await sessions.start(USER, START)
    assert session.session_max_age(START) == timedelta(days=7)

    extended = await sessions.extend(session, at(days=26))
    assert extended is not None
    # 4 days are left of the 30, fewer than the 7 days that a use adds
    assert extended.session_max_age(at(days=26)) == timedelta(days=4)

    _, guest = await sessions.start(GUEST_USER, START)
    assert guest.session_max_age(START) == timedelta(hours=24)


async def test_a_login_ends_the_session_the_client_had_before(sessions, session):
    old_id, old = await sessions.start(GUEST_USER, START)
    await VersionRepository(session).save_version("g1", None)
    await sessions.add_guest_version(old, "g1")
    assert (await sessions.find(old_id, START)).guest_version_ids == frozenset({"g1"})

    new_id, new = await sessions.log_in(old, USER, at(minutes=1))

    assert new_id != old_id
    assert await sessions.find(old_id, at(minutes=1)) is None
    assert (await sessions.find(new_id, at(minutes=1))) == new
    assert new.guest_version_ids == frozenset()


async def test_an_ended_session_is_not_found(sessions):
    session_id, session = await sessions.start(USER, START)

    await sessions.end(session)

    assert await sessions.find(session_id, START) is None
