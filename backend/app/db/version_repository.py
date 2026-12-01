from collections.abc import Collection, Mapping
from typing import NamedTuple

from sqlalchemy import Integer, String, delete, func, insert, literal, select, update
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import schemas
from app.core.ownership import OwnedProject, OwnedVersion
from app.core.schemas import FileType
from app.db.database import DbSession
from app.db.models import File, Project, ProjectVersion, VersionFile
from app.utils.ids import new_version_id


class VersionOwner(NamedTuple):
    project_id: int
    user_id: str


class VersionRepository:
    """The versions and their files. A method that reads or changes a version takes an `OwnedVersion`, and one that adds
    a version to a project takes an `OwnedProject` (app/core/ownership.py)."""

    def __init__(self, db_session: AsyncSession):
        self.db_session = db_session

    async def save_version(self, project: OwnedProject | None, note: str | None = None) -> OwnedVersion:
        """A new, empty version of the project, or a guest's version (in no project) if `project` is None."""
        project_id = project.id if project is not None else None
        version_id = new_version_id()
        await self.db_session.execute(
            insert(ProjectVersion).values(
                id=version_id,
                note=note,
                project_id=project_id,
                version_number=await self._next_version_number(project_id),
            )
        )
        return OwnedVersion(id=version_id, project=project)

    async def get_version(self, version: OwnedVersion) -> schemas.Version | None:
        result = await self.db_session.execute(
            select(
                ProjectVersion.id,
                ProjectVersion.created,
                ProjectVersion.updated,
                ProjectVersion.version_number,
                ProjectVersion.note,
            ).where(ProjectVersion.id == version.id)
        )
        row = result.one_or_none()
        if row is None:
            return None
        return schemas.Version(
            id=row.id, created=row.created, updated=row.updated, version_number=row.version_number, note=row.note
        )

    async def get_owner(self, version_id: str) -> VersionOwner | None:
        """The project the version is in, and the user whose project it is. None for a version that does not exist or is
        in no project (a guest's version). This is what the ownership check (app/services/ownership_service.py) asks, so it takes
        a plain id."""
        result = await self.db_session.execute(
            select(ProjectVersion.project_id, Project.user_id)
            .join(Project, ProjectVersion.project_id == Project.id)
            .where(ProjectVersion.id == version_id)
        )
        row = result.one_or_none()
        return None if row is None else VersionOwner(project_id=row.project_id, user_id=row.user_id)

    async def get_version_details(self, version: OwnedVersion) -> schemas.VersionDetails:
        files = await self._files(version.id)
        state = await self.db_session.scalar(select(ProjectVersion.state).where(ProjectVersion.id == version.id))
        # A version that has never had its state saved has no state to return, which is an error (as in Kotlin)
        return schemas.VersionDetails(state=state, files=files)  # ty: ignore[invalid-argument-type]

    async def save_version_state(self, version: OwnedVersion, state: str) -> None:
        await self.db_session.execute(update(ProjectVersion).where(ProjectVersion.id == version.id).values(state=state))

    async def update_version_note(self, version: OwnedVersion, note: str) -> None:
        await self.db_session.execute(update(ProjectVersion).where(ProjectVersion.id == version.id).values(note=note))

    async def delete_version(self, version: OwnedVersion) -> None:
        """Soft delete."""
        await self.db_session.execute(
            update(ProjectVersion).where(ProjectVersion.id == version.id).values(deleted=True)
        )

    async def copy_version(self, parent: OwnedVersion, project: OwnedProject, note: str | None = None) -> OwnedVersion:
        """A new version of the project, with the state and files of the parent version. The project can be the parent's
        own, or another one (promote copies a version into a new project this way)."""
        version_id = new_version_id()
        await self._insert_with_parent_state(
            parent.id, version_id, project.id, note, await self._next_version_number(project.id)
        )
        await self._copy_files(parent.id, version_id)
        return OwnedVersion(id=version_id, project=project)

    async def clone_versions(self, source: OwnedProject, target: OwnedProject) -> None:
        """Copies every version of the source project, deleted ones too, into the target project (another user's),
        with their version numbers, dates, state and files. The copies have no note and are not deleted."""
        version_ids = await self.db_session.scalars(
            select(ProjectVersion.id)
            .where(ProjectVersion.project_id == source.id)
            .order_by(ProjectVersion.version_number)
        )
        for version_id in list(version_ids):
            await self._clone_version(version_id, new_version_id(), target.id)

    async def _clone_version(self, parent_version_id: str, clone_id: str, new_project_id: int) -> None:
        await self.db_session.execute(
            insert(ProjectVersion).from_select(
                [
                    ProjectVersion.project_id,
                    ProjectVersion.id,
                    ProjectVersion.note,
                    ProjectVersion.version_number,
                    ProjectVersion.state,
                    ProjectVersion.created,
                    ProjectVersion.updated,
                ],
                select(
                    literal(new_project_id, Integer),
                    literal(clone_id, String),
                    literal(None, String),
                    ProjectVersion.version_number,
                    ProjectVersion.state,
                    ProjectVersion.created,
                    ProjectVersion.updated,
                ).where(ProjectVersion.id == parent_version_id),
            )
        )
        await self._copy_files(parent_version_id, clone_id)

    async def get_version_files(
        self, version: OwnedVersion, types: Collection[FileType] | None = None
    ) -> dict[FileType, schemas.VersionFile]:
        """Returns the files of the version by file type, only for these file types if `types` is given."""
        return await self._files(version.id, types)

    async def _files(
        self, version_id: str, types: Collection[FileType] | None = None
    ) -> dict[FileType, schemas.VersionFile]:
        query = select(
            VersionFile.hash,
            VersionFile.filename,
            VersionFile.type,
            VersionFile.from_adr,
            VersionFile.resource_url,
        ).where(VersionFile.version == version_id)
        if types is not None:
            query = query.where(VersionFile.type.in_(types))
        result = await self.db_session.execute(query)
        return {
            FileType(row.type): schemas.VersionFile(
                hash=row.hash, filename=row.filename, from_adr=row.from_adr, resource_url=row.resource_url
            )
            for row in result
        }

    async def save_new_hash(self, file_hash: str) -> None:
        """Records that a file with this hash exists. Does nothing if the hash is already recorded.

        Two requests can upload the same file at the same time. Both requests reach this point, so the database ignores
        the second insert."""
        # `on_conflict_do_nothing` is only on the insert of the dialect, not on SQLAlchemy's generic `insert`. Production
        # uses Postgres and the tests use SQLite.
        dialect_insert = postgresql.insert if self.db_session.get_bind().dialect.name == "postgresql" else sqlite.insert
        await self.db_session.execute(dialect_insert(File).values(hash=file_hash).on_conflict_do_nothing())

    async def hashes_exist(self, hashes: Collection[str]) -> bool:
        """Whether an upload recorded every one of these hashes."""
        wanted = set(hashes)
        if not wanted:
            return True
        known = set(await self.db_session.scalars(select(File.hash).where(File.hash.in_(wanted))))
        return known == wanted

    async def save_version_file(self, version: OwnedVersion, file_type: FileType, file: schemas.VersionFile) -> None:
        """Makes this file the version's file for its file type. It replaces the old file.

        This is Kotlin's logic: update the version's row for the file type if there is one, otherwise insert a row. Two
        requests that upload a file type that the version has no file for yet, at the same time, can both insert.
        Kotlin has the same problem. The fix is a unique constraint on `(version, type)` and one `insert ... on conflict
        do update`, but Kotlin shares this database, so it waits until Kotlin is gone (porting checklist, "Deferred")."""
        values = {
            "hash": file.hash,
            "filename": file.filename,
            "from_adr": file.from_adr,
            "resource_url": file.resource_url,
        }
        has_file = await self.db_session.scalar(
            select(VersionFile.type).where(VersionFile.version == version.id, VersionFile.type == file_type).limit(1)
        )
        if has_file is None:
            await self.db_session.execute(insert(VersionFile).values(version=version.id, type=file_type, **values))
        else:
            await self.db_session.execute(
                update(VersionFile)
                .where(VersionFile.version == version.id, VersionFile.type == file_type)
                .values(**values)
            )

    async def remove_version_file(self, version: OwnedVersion, file_type: FileType) -> None:
        """Removes the file from the version. The file stays on the share, because other versions can use it."""
        await self.db_session.execute(
            delete(VersionFile).where(VersionFile.version == version.id, VersionFile.type == file_type)
        )

    async def set_files_for_version(
        self, version: OwnedVersion, files: Mapping[FileType, schemas.VersionFile | None]
    ) -> None:
        """Replaces the version's files. Runs in the request's transaction, so it all happens or none of it does.

        An upload must have recorded every hash (`hashes_exist`), or the database raises a foreign key error."""
        await self._set_files(version.id, files)

    async def _set_files(self, version_id: str, files: Mapping[FileType, schemas.VersionFile | None]) -> None:
        await self.db_session.execute(delete(VersionFile).where(VersionFile.version == version_id))
        rows = [
            {
                "version": version_id,
                "type": file_type,
                "hash": file.hash,
                "filename": file.filename,
                "from_adr": file.from_adr,
                "resource_url": file.resource_url,
            }
            for file_type, file in files.items()
            if file is not None
        ]
        if rows:
            await self.db_session.execute(insert(VersionFile), rows)

    async def _insert_with_parent_state(
        self, parent_version_id: str, new_version_id: str, project_id: int, note: str | None, version_number: int
    ) -> None:
        parent_state = select(ProjectVersion.state).where(ProjectVersion.id == parent_version_id).scalar_subquery()
        await self.db_session.execute(
            insert(ProjectVersion).values(
                id=new_version_id, note=note, project_id=project_id, version_number=version_number, state=parent_state
            )
        )

    async def _copy_files(self, parent_version_id: str, new_version_id: str) -> None:
        await self._set_files(new_version_id, await self._files(parent_version_id))

    async def _next_version_number(self, project_id: int | None) -> int:
        if project_id is None:
            # A guest's version is in no project, so it is the first. Counting all the versions with no project would
            # number one guest's version after every other guest's (Kotlin's `PROJECT_ID.eq(null)` matched no row)
            return 1
        highest = await self.db_session.scalar(
            select(func.max(ProjectVersion.version_number)).where(ProjectVersion.project_id == project_id)
        )
        return (highest or 0) + 1


def get_version_repository(db_session: DbSession) -> VersionRepository:
    return VersionRepository(db_session)
