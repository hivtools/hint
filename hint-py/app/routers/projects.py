"""Projects and their versions (Kotlin: ProjectsController).

All of these need a logged in user. An endpoint that names a project or version in its path takes it as `ProjectOfUser`
or `VersionOfUser`, which check that it is the user's before the endpoint runs. The version a browser tab is working on
is not kept in a session here: the tab sends it in the X-Version-Id header (see `requested_version_id`) and keeps track
of it itself. The rules are in `ProjectService` (app/services/project_service.py).
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.core import schemas
from app.core.dependencies import (
    LoggedInUser,
    ParentVersionOfUser,
    ProjectOfUser,
    VersionOfUser,
    requested_version_id,
)
from app.core.schemas import SuccessResponse, empty_success, success
from app.services.project_service import ProjectService, get_project_service

router = APIRouter()

Service = Annotated[ProjectService, Depends(get_project_service)]


@router.post("/project")
async def new_project(
    body: schemas.NewProjectRequest, user: LoggedInUser, service: Service
) -> SuccessResponse[schemas.Project]:
    return success(await service.create_project(user.id, body.name, body.note, body.is_uploaded))


@router.post("/project/{project_id}/clone")
async def clone_project_to_user(
    project: ProjectOfUser, body: schemas.CloneProjectRequest, user: LoggedInUser, service: Service
) -> SuccessResponse[None]:
    await service.clone_project_to_user(user.id, project, body.emails)
    return success(None)


@router.post("/project/{project_id}/version")
async def new_version(
    parent: ParentVersionOfUser, body: schemas.NewVersionRequest, service: Service
) -> SuccessResponse[schemas.Version]:
    return success(await service.new_version(parent, body.note))


@router.post("/project/{project_id}/version/{version_id}/state")
async def upload_state(version: VersionOfUser, request: Request, service: Service) -> SuccessResponse[bool]:
    # The state is stored exactly as it was sent, whatever the content type
    await service.save_version_state(version, (await request.body()).decode("utf-8"))
    return empty_success()


@router.post("/project/{project_id}/version/{version_id}/promote")
async def promote_version(
    version: VersionOfUser, body: schemas.PromoteVersionRequest, user: LoggedInUser, service: Service
) -> SuccessResponse[schemas.Project]:
    # Kotlin did not check the version, so a user could copy anyone's version (quirk 30 in contract-tests/QUIRKS.md, D15)
    return success(await service.promote_version(user.id, version, body.name, body.note))


@router.post("/project/{project_id}/note")
async def update_project_note(
    project: ProjectOfUser, body: schemas.NoteRequest, service: Service
) -> SuccessResponse[bool]:
    await service.update_project_note(project, body.note)
    return empty_success()


@router.post("/project/{project_id}/version/{version_id}/note")
async def update_version_note(
    version: VersionOfUser, body: schemas.NoteRequest, service: Service
) -> SuccessResponse[bool]:
    await service.update_version_note(version, body.note)
    return empty_success()


@router.get("/project/{project_id}/version/{version_id}")
async def load_version_details(version: VersionOfUser, service: Service) -> SuccessResponse[schemas.VersionDetails]:
    return success(await service.get_version_details(version))


# Only this URL, with the trailing slash, is the API. /projects without it is a page of the Vue app, which Kotlin
# serves, so do not add a route for it here (and see the nginx config)
@router.get("/projects/")
async def get_projects(user: LoggedInUser, service: Service) -> SuccessResponse[list[schemas.Project]]:
    return success(await service.get_projects(user.id))


@router.delete("/project/{project_id}/version/{version_id}")
async def delete_version(version: VersionOfUser, service: Service) -> SuccessResponse[bool]:
    await service.delete_version(version)
    return empty_success()


@router.delete("/project/{project_id}")
async def delete_project(project: ProjectOfUser, service: Service) -> SuccessResponse[bool]:
    await service.delete_project(project)
    return empty_success()


@router.get("/project/current")
async def get_current_project(
    user: LoggedInUser, service: Service, version_id: Annotated[str | None, Depends(requested_version_id)]
) -> SuccessResponse[schemas.CurrentProject]:
    return success(await service.get_current_project(user, version_id))


@router.post("/project/{project_id}/rename")
async def rename_project(
    project: ProjectOfUser, body: schemas.RenameProjectRequest, service: Service
) -> SuccessResponse[bool]:
    await service.rename_project(project, body.name, body.note)
    return empty_success()
