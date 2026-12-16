import pytest

from app.db.user_repository import UserRepository
from tests.support import OTHER_USER, USER


@pytest.fixture
def users(session) -> UserRepository:
    return UserRepository(session)


async def test_find_user_id(users):
    assert await users.find_user_id(USER) == USER


async def test_find_user_id_ignores_case_and_returns_the_stored_spelling(users):
    assert await users.find_user_id(OTHER_USER.upper()) == OTHER_USER


async def test_find_user_id_of_an_unknown_user(users):
    assert await users.find_user_id("nobody@example.com") is None


async def test_has_user(users):
    assert await users.has_user(USER)
    assert not await users.has_user("nobody@example.com")


async def test_find_or_add_user_adds_a_new_user_once(users):
    assert await users.find_or_add_user("New@Example.com") == "New@Example.com"
    assert await users.find_or_add_user("new@example.com") == "New@Example.com"
    assert await users.find_user_id("NEW@example.com") == "New@Example.com"
