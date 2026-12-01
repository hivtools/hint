from sqlalchemy import func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import InvalidEmailError
from app.db.database import DbSession
from app.db.models import User

# The user of anyone who has not logged in. The `user` table has a row with this id, and a guest's session has no user
# (`web_session.user_id` is NULL). This is the one name for them.
GUEST_USER = "guest"


class UserRepository:
    def __init__(self, db_session: AsyncSession):
        self.db_session = db_session

    async def find_user_id(self, email: str) -> str | None:
        """The id of the user with this email (ignoring case), or None if there is no such user. `guest` is the guest
        user."""
        if email == GUEST_USER:
            return await self.db_session.scalar(select(User.id).where(User.id == GUEST_USER))
        return await self._find_by_email(email)

    async def find_or_add_user(self, email: str) -> str:
        """The id of the user with this email (ignoring case), after adding them if there is none (a first login).
        A new user's id and username are the email, and they have no password. Nobody logs in as the guest user."""
        user_id = await self._find_by_email(email)
        if user_id is not None:
            return user_id
        await self.db_session.execute(insert(User).values(id=email, username=email))
        return email

    async def _find_by_email(self, email: str) -> str | None:
        if "@" not in email:
            raise InvalidEmailError
        return await self.db_session.scalar(
            select(User.id).where(func.lower(User.username) == email.lower()).order_by(User.id).limit(1)
        )


def get_user_repository(db_session: DbSession) -> UserRepository:
    return UserRepository(db_session)
