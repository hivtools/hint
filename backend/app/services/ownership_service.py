"""Which projects and versions a user may use.

Every check that a project or version is the user's is here, and this is the only module that makes an `OwnedProject`
or `OwnedVersion` from an id (app/core/ownership.py). The endpoints get them through the dependencies in
app/core/dependencies.py, and `ProjectService` uses the same checks for the two ids that come from elsewhere (the
version a tab sends to `GET /project/current` and the project of an error report).

A logged in user may use their own projects and the versions in them. A guest has no projects, so they may use only the
versions the server gave to them (`POST /guest/version`), which are in no project.
"""

from typing import Annotated

from fastapi import Depends

from app.core.errors import InvalidVersionError, LoginRequiredError, ProjectDoesNotExistError, VersionDoesNotExistError
from app.core.ownership import OwnedProject, OwnedVersion, User
from app.db.project_repository import ProjectRepository, get_project_repository
from app.db.version_repository import VersionRepository, get_version_repository


class OwnershipService:
    def __init__(self, projects: ProjectRepository, versions: VersionRepository):
        self.projects = projects
        self.versions = versions

    async def find_owned_project(self, project_id: int, user: User) -> OwnedProject | None:
        """The project, if it is the user's, otherwise None. A guest has no projects."""
        if user.is_guest or await self.projects.get_owner(project_id) != user.id:
            return None
        return OwnedProject(id=project_id)

    async def find_owned_version(self, version_id: str, user: User) -> OwnedVersion | None:
        """The version, if it is in one of the user's projects, otherwise None. Deleted versions count, as in Kotlin."""
        owner = await self.versions.get_owner(version_id)
        if owner is None or owner.user_id != user.id:
            return None
        return OwnedVersion(id=version_id, project=OwnedProject(id=owner.project_id))

    async def owned_project(self, project_id: int, user: User) -> OwnedProject:
        """The project, which must be the user's. Anything else is projectDoesNotExist, so a user cannot tell someone
        else's project from one that does not exist."""
        project = await self.find_owned_project(project_id, user)
        if project is None:
            raise ProjectDoesNotExistError
        return project

    async def owned_version(self, project_id: int, version_id: str, user: User) -> OwnedVersion:
        """The version, which must be in this project, and the project must be the user's. Anything else is
        versionDoesNotExist."""
        version = await self.find_owned_version(version_id, user)
        if version is None or version.project is None or version.project.id != project_id:
            raise VersionDoesNotExistError
        return version

    async def current_version(self, user: User, version_id: str | None) -> OwnedVersion:
        """The version a request works on (the one its browser tab sends), which the user must be able to use.

        Anything the user may not use, including no version at all, is INVALID_VERSION, and the Vue app then clears the
        tab's state and starts again from the Projects page. A version id is hard to guess, but that is not what keeps
        users out of each other's files: this check is.

        One exception: a guest with a version of a project is a user whose login has ended (they logged out in another
        tab, or their login expired). That is LoginRequiredError, as for any endpoint that needs a login: the Vue app
        sends them to the login page and the tab keeps its state, so after the login it goes on with the same project
        (target design R6). If they log in as someone else, the version is not theirs and they get INVALID_VERSION then.
        """
        if not version_id:
            raise InvalidVersionError
        if user.is_guest:
            if version_id in user.guest_version_ids:
                # A guest's version is in no project
                return OwnedVersion(id=version_id, project=None)
            if await self.versions.get_owner(version_id) is not None:
                raise LoginRequiredError
            raise InvalidVersionError
        owned = await self.find_owned_version(version_id, user)
        if owned is None:
            raise InvalidVersionError
        return owned


def get_ownership_service(
    projects: Annotated[ProjectRepository, Depends(get_project_repository)],
    versions: Annotated[VersionRepository, Depends(get_version_repository)],
) -> OwnershipService:
    return OwnershipService(projects, versions)
