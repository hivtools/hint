"""The users, and the versions of the guests.

- `GET /user/{email}/exists`: whether a user has this email (ignoring case). The Vue app asks it before it shares or
  copies a project to someone. Only for a logged in user: it tells whether someone has an account.
- `POST /guest/version`: a guest has no projects, so each guest tab asks for a version of its own here. The session
  remembers which versions it gave out, and only those are the guest's (see `current_version_id`).
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Response

from app.core import schemas
from app.core.config import SettingsDep
from app.core.dependencies import LoggedInUser
from app.core.errors import GuestsOnlyError
from app.core.ownership import GUEST_USER
from app.core.session_cookie import CurrentWebSession, Sessions, set_session_cookie
from app.services.project_service import ProjectService, get_project_service
from app.services.users_service import Users
from app.utils import clock

router = APIRouter(tags=["users"])


@router.get("/user/{email}/exists")
async def user_exists(email: str, _: LoggedInUser, users: Users) -> schemas.SuccessResponse[bool]:
    return schemas.success(await users.find_user_id(email) is not None)


@router.post("/guest/version")
async def new_guest_version(
    response: Response,
    session: CurrentWebSession,
    sessions: Sessions,
    settings: SettingsDep,
    service: Annotated[ProjectService, Depends(get_project_service)],
) -> schemas.SuccessResponse[schemas.Version]:
    if session is not None and not session.is_guest:
        raise GuestsOnlyError
    if session is None:
        # The first thing that a new guest needs a session for
        now = clock.utc_now()
        session_id, session = await sessions.start(GUEST_USER, now)
        set_session_cookie(response, settings, session_id, session, now)
    version = await service.new_guest_version()
    await sessions.add_guest_version(session, version.id)
    return schemas.success(version)
