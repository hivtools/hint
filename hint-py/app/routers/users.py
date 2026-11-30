"""The users, and the versions of the guests.

- `GET /user/{email}/exists`: whether a user has this email (ignoring case). The Vue app asks it before it shares or
  copies a project to someone. Only for a logged in user: it tells whether someone has an account.
- `POST /guest/version`: a guest has no projects, so each guest tab asks for a version of its own here. The session
  remembers which versions it gave out, and only those are the guest's (see `current_version_id`).
"""

import uuid

from fastapi import APIRouter, Response

from app.core import schemas
from app.core.dependencies import LoggedInUser, Users, Versions
from app.core.errors import GuestsOnlyError
from app.services.web_sessions import CurrentWebSession, Sessions

router = APIRouter(tags=["users"])


@router.get("/user/{email}/exists")
async def user_exists(email: str, _: LoggedInUser, users: Users) -> schemas.SuccessResponse[bool]:
    return schemas.success(await users.find_user_id(email) is not None)


@router.post("/guest/version")
async def new_guest_version(
    response: Response,
    session: CurrentWebSession,
    sessions: Sessions,
    versions: Versions,
) -> schemas.SuccessResponse[schemas.Version]:
    if session is not None and not session.is_guest:
        raise GuestsOnlyError
    if session is None:
        # The first thing that a new guest needs a session for
        session = await sessions.start_guest(response)
    version_id = str(uuid.uuid4())
    await versions.save_version(version_id, None)
    await sessions.add_guest_version(session, version_id)
    return schemas.success(await versions.get_version(version_id))
