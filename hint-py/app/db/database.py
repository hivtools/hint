from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.core.errors import HintError


def create_engine(settings: Settings) -> AsyncEngine:
    # Does not connect yet, the first query does.
    # hide_parameters: the message of a database error has the values that the statement was run with (for example the
    # email of a user), and the message goes to the log. With this it says that they are hidden.
    return create_async_engine(settings.database_url, hide_parameters=True)


def create_db_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


async def get_db_session(request: Request) -> AsyncIterator[AsyncSession]:
    """One db session, and one transaction, per request: committed when the endpoint returns, rolled back if it raises.

    The one exception is an error that keeps the changes (`HintError.keeping_changes()`): the transaction is committed,
    and then the user gets the error. A refused input file is taken off the version this way.

    Closing the session rolls back anything that was not committed."""
    async with request.app.state.db_session_factory() as db_session:
        try:
            yield db_session
        except HintError as error:
            if error.keeps_changes:
                await db_session.commit()
            raise
        await db_session.commit()


# scope="function" makes the commit happen as soon as the endpoint returns, before the response is sent. By default
# FastAPI runs the cleanup of a dependency after the response has gone out, so a client could get its 200 and send the
# next request before the commit, or never find out that the commit failed.
DbSession = Annotated[AsyncSession, Depends(get_db_session, scope="function")]
