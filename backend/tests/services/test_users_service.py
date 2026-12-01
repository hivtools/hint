"""Finding a user by their email (app/services/users_service.py), through its own interface."""

import pytest

from app.core.errors import InvalidEmailError
from app.db.user_repository import UserRepository
from app.services.users_service import UsersService
from tests.support import OTHER_USER, USER


@pytest.fixture
def users(session) -> UsersService:
    return UsersService(UserRepository(session))


async def test_a_user_is_found_by_email_ignoring_case(users):
    assert await users.find_user_id(USER) == USER
    assert await users.find_user_id(OTHER_USER.upper()) == OTHER_USER


async def test_an_unknown_email_has_no_user(users):
    assert await users.find_user_id("nobody@example.com") is None


async def test_the_guest_user_is_found_by_name(users):
    assert await users.find_user_id("guest") == "guest"


async def test_an_email_has_to_have_an_at_sign(users):
    with pytest.raises(InvalidEmailError):
        await users.find_user_id("not-an-email")


@pytest.mark.parametrize("email", ["not-an-email", "guest"])
async def test_only_an_email_can_log_in(users, email):
    with pytest.raises(InvalidEmailError):
        await users.find_or_add_user(email)


async def test_a_first_login_adds_the_user(users):
    assert await users.find_user_id("new@example.com") is None
    assert await users.find_or_add_user("new@example.com") == "new@example.com"
    assert await users.find_user_id("new@example.com") == "new@example.com"
