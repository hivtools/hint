"""Finding a user by their email: to share a project with them, to copy a project to the support user, and at a login.

The users are found by email, ignoring case, and only an email (something with an "@") is looked up: anything else is
invalidEmail. The one name that is not an email is `guest`, the guest user, which can be found but cannot log in.
"""

from typing import Annotated

from fastapi import Depends

from app.core.errors import InvalidEmailError
from app.core.ownership import GUEST_USER
from app.db.user_repository import UserRepository, get_user_repository


class UsersService:
    def __init__(self, users: UserRepository):
        self.users = users

    async def find_user_id(self, email: str) -> str | None:
        """The id of the user with this email, or None if there is no such user. `guest` is the guest user."""
        if email == GUEST_USER:
            return GUEST_USER if await self.users.has_user(GUEST_USER) else None
        return await self.users.find_user_id(_email(email))

    async def find_or_add_user(self, email: str) -> str:
        """The id of the user with this email, after adding them if there is none (a first login). Nobody logs in as the
        guest user."""
        return await self.users.find_or_add_user(_email(email))


def _email(email: str) -> str:
    if "@" not in email:
        raise InvalidEmailError
    return email


def get_users_service(users: Annotated[UserRepository, Depends(get_user_repository)]) -> UsersService:
    return UsersService(users)


Users = Annotated[UsersService, Depends(get_users_service)]
