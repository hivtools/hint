"""The files of the version in a request, as the database records them. This module tells hintr where the files are. It
also records, removes and sets them. A new input file comes in through `app/services/input_file_service.py`.

A change to a version's files is saved at once, whatever happens later in the request: `record` and `remove` commit
the request's transaction as soon as they have written. Once a file is taken in, the version keeps it, whether or not
it turns out to be valid. The Vue app takes the old file off the screen as soon as an upload starts, so the version must
not keep showing it after a failure.

The `hash` of a version's file is its stored name in the uploads folder (`HASH.extension`), not only the hash. The name
`hash` stays because it is the name of the database column and of the field in the JSON that the Vue app reads.
"""

from collections.abc import Mapping
from typing import Annotated

import structlog
from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import schemas
from app.core.dependencies import current_version_id
from app.core.errors import LoadFailedError, MissingUploadFileError
from app.core.ownership import OwnedVersion
from app.core.schemas import FileType
from app.db.database import DbSession
from app.db.version_repository import VersionRepository
from app.storage.uploads import Uploads, UploadStorage

log = structlog.get_logger()


class VersionFiles:
    """Works on the files of the version in the request. `current_version_id` has already checked that the user can use
    the version."""

    def __init__(self, version: OwnedVersion, db_session: AsyncSession, storage: UploadStorage):
        self._version = version
        # The request's session. A change to the files commits it at once (see the top of this module)
        self._db_session = db_session
        self._versions = VersionRepository(db_session)
        self._storage = storage

    def _for_hintr(self, file: schemas.VersionFile) -> schemas.HintrFile:
        return schemas.HintrFile(
            path=self._storage.path_for_hintr(file.hash),
            hash=file.hash,
            filename=file.filename,
            from_adr=file.from_adr,
            resource_url=file.resource_url,
        )

    async def get_files(self, *types: FileType) -> dict[FileType, schemas.HintrFile]:
        """Returns the files of the version for these file types, by file type. A file type with no file is not in the
        result."""
        files = await self._versions.get_version_files(self._version, types)
        return {file_type: self._for_hintr(file) for file_type, file in files.items()}

    async def get_file(self, file_type: FileType) -> schemas.HintrFile | None:
        return (await self.get_files(file_type)).get(file_type)

    async def record(self, file_type: FileType, file: schemas.VersionFile) -> schemas.HintrFile:
        """Makes a stored file the version's file for this file type. It replaces the old file. The change is saved at
        once, whatever happens later in the request.

        The file must be on the share already, so that no database row points at a missing file. If it is not, that is a
        mistake in this API and not something the user can fix, so it is an unexpected error and nothing is recorded."""
        if not await self._storage.exists(file.hash):
            log.error("File recorded before it was stored", stored_name=file.hash, file_type=file_type.value)
            raise MissingUploadFileError(file.hash)
        await self._versions.save_new_hash(file.hash)
        await self._versions.save_version_file(self._version, file_type, file)
        await self._db_session.commit()
        return self._for_hintr(file)

    async def remove(self, file_type: FileType) -> None:
        """Takes the version's file of this type off. The change is saved at once, whatever happens later in the
        request."""
        await self._versions.remove_version_file(self._version, file_type)
        await self._db_session.commit()

    async def set_all(self, files: Mapping[FileType, schemas.VersionFile | None]) -> None:
        """Replaces all the files of the version. A file must have been uploaded before, by anyone: a hash that no
        upload recorded is `LoadFailedError`, and nothing changes.

        The share is not checked here, unlike in `record`. These are the files of a saved project, which the browser sends
        back. A file that was uploaded once but is not on the share now is still set, so that loading a project gives the
        same answer as it always has. The missing file shows up when the file is used."""
        if not await self._versions.hashes_exist({file.hash for file in files.values() if file is not None}):
            raise LoadFailedError
        await self._versions.set_files_for_version(self._version, files)


def get_version_files(
    version: Annotated[OwnedVersion, Depends(current_version_id)], db_session: DbSession, storage: Uploads
) -> VersionFiles:
    return VersionFiles(version, db_session, storage)


Files = Annotated[VersionFiles, Depends(get_version_files)]
