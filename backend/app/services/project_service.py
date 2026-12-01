"""Projects and their versions: everything the project endpoints, `POST /guest/version` and the error report do to them.

A project or version named in a request is checked before it gets here (by `OwnershipService`, through the
dependencies in app/core/dependencies.py), and comes in as an `OwnedProject` or `OwnedVersion`. The two that come from
elsewhere, the version a tab sends to `GET /project/current` and the project in an error report, are checked here with
the same `OwnershipService`.
"""

from typing import Annotated

import structlog
from fastapi import Depends

from app.core import schemas
from app.core.errors import EmptyBodyError, ProjectDoesNotExistError, UserDoesNotExistError, VersionDoesNotExistError
from app.core.ownership import OwnedProject, OwnedVersion, User
from app.db.project_repository import ProjectRepository, get_project_repository
from app.db.version_repository import VersionRepository, get_version_repository
from app.services.ownership_service import OwnershipService, get_ownership_service
from app.services.users_service import UsersService, get_users_service

log = structlog.get_logger()


class ProjectService:
    def __init__(
        self, projects: ProjectRepository, versions: VersionRepository, users: UsersService, ownership: OwnershipService
    ):
        self.projects = projects
        self.versions = versions
        self.users = users
        self.ownership = ownership

    async def get_projects(self, user_id: str) -> list[schemas.Project]:
        return await self.projects.get_projects(user_id)

    async def get_current_project(self, user: User, version_id: str | None) -> schemas.CurrentProject:
        """The project and version that a tab says it is working on. A version the user may not use is not an error: the
        answer has no project, and the Vue app starts from the Projects page."""
        owned = await self.ownership.find_owned_version(version_id, user) if version_id else None
        if owned is None:
            return schemas.CurrentProject(project=None, version=None)
        version = await self._version(owned)
        project = await self._project(owned.project) if owned.project is not None else None
        return schemas.CurrentProject(project=project, version=version)

    async def create_project(
        self, owner: str, name: str, note: str | None, is_uploaded: bool | None
    ) -> schemas.Project:
        """A new project, with its first version."""
        project = await self.projects.save_new_project(owner, name, note=note, is_uploaded=is_uploaded)
        version = await self.versions.save_version(project)
        # As in Kotlin, the project that is returned does not have the note
        return schemas.Project(
            id=project.id, name=name, versions=[await self._version(version)], is_uploaded=is_uploaded
        )

    async def rename_project(self, project: OwnedProject, name: str, note: str | None) -> None:
        await self.projects.rename_project(project, name, note)

    async def update_project_note(self, project: OwnedProject, note: str) -> None:
        await self.projects.update_project_note(project, note)
        log.info("Updated project notes", project=project.id)

    async def delete_project(self, project: OwnedProject) -> None:
        await self.projects.delete_project(project)

    async def new_version(self, parent: OwnedVersion, note: str | None) -> schemas.Version:
        """A new version of the parent's project, with the state and files of the parent. A guest's version is in no
        project, so it cannot be a parent."""
        if parent.project is None:
            raise VersionDoesNotExistError
        return await self._version(await self.versions.copy_version(parent, parent.project, note))

    async def new_guest_version(self) -> schemas.Version:
        """A version for a guest, in no project. The caller must remember that it is the guest's."""
        return await self._version(await self.versions.save_version(None))

    async def get_version_details(self, version: OwnedVersion) -> schemas.VersionDetails:
        return await self.versions.get_version_details(version)

    async def save_version_state(self, version: OwnedVersion, state: str) -> None:
        """Stores the state exactly as the browser sent it. An empty state is refused."""
        if not state:
            raise EmptyBodyError
        await self.versions.save_version_state(version, state)

    async def update_version_note(self, version: OwnedVersion, note: str) -> None:
        await self.versions.update_version_note(version, note)

    async def delete_version(self, version: OwnedVersion) -> None:
        await self.versions.delete_version(version)

    async def promote_version(self, owner: str, version: OwnedVersion, name: str, note: str | None) -> schemas.Project:
        """A new project, whose first version is a copy of this one (with its state and files)."""
        project = await self.projects.save_new_project(owner, name)
        promoted = await self.versions.copy_version(version, project, note)
        return schemas.Project(id=project.id, name=name, versions=[await self._version(promoted)])

    async def clone_project_to_user(self, user_id: str, project: OwnedProject, emails: list[str]) -> None:
        """Gives each of the users a copy of the project (and all its versions), marked as shared by user_id."""
        log.info("Cloning project", project=project.id, users=len(emails))
        target_user_ids = [await self._user_id(email) for email in emails]
        await self._clone(user_id, project, target_user_ids)

    async def copy_to_support_user(self, user: User, project_id: int, support_email: str) -> None:
        """Gives the support user a copy of a project of the user, for an error report. The project comes from the body
        of the report, so it is checked here.

        The support user is looked up first, so a missing support user is userDoesNotExist even when the project is not
        the user's. A project that is not the user's (or does not exist) is projectDoesNotExist. A guest has no
        projects."""
        log.info("Copying project to the support user", project=project_id)
        support_user_id = await self._user_id(support_email)
        project = await self.ownership.owned_project(project_id, user)
        await self._clone(user.id, project, [support_user_id])

    async def _user_id(self, email: str) -> str:
        user_id = await self.users.find_user_id(email)
        if user_id is None:
            raise UserDoesNotExistError
        return user_id

    async def _clone(self, user_id: str, project: OwnedProject, target_user_ids: list[str]) -> None:
        name = (await self._project(project)).name
        for target in target_user_ids:
            copy = await self.projects.save_new_project(target, name, shared_by=user_id)
            await self.versions.clone_versions(project, copy)

    async def _project(self, project: OwnedProject) -> schemas.Project:
        found = await self.projects.get_project(project)
        if found is None:
            raise ProjectDoesNotExistError
        return found

    async def _version(self, version: OwnedVersion) -> schemas.Version:
        found = await self.versions.get_version(version)
        if found is None:
            raise VersionDoesNotExistError
        return found


def get_project_service(
    projects: Annotated[ProjectRepository, Depends(get_project_repository)],
    versions: Annotated[VersionRepository, Depends(get_version_repository)],
    users: Annotated[UsersService, Depends(get_users_service)],
    ownership: Annotated[OwnershipService, Depends(get_ownership_service)],
) -> ProjectService:
    return ProjectService(projects, versions, users, ownership)
