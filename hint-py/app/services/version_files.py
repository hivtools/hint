"""The files of the version in a request, as the database records them. This module says where each file is for hintr,
and records, removes and sets the files. A new input file comes in through `app/services/input_file_service.py`, and
which files each call to hintr needs is in `app/services/version_hintr_service.py`.

The `hash` of a version's file is its stored name in the uploads folder (`HASH.extension`), not only the hash. The name
`hash` stays because it is the name of the database column and of the field in the JSON that the Vue app reads.

There are two ways to get the files. `Files` checks the version before the endpoint runs, so an endpoint that changes
the files does nothing for a version that the user may not use (an upload is not even written). `FilesWhenRead` checks
it the first time a file is read or changed, so an endpoint that does not always read the files needs no version when
it does not.
"""

from collections.abc import Mapping
from typing import Annotated

import structlog
from fastapi import Depends

from app.core import schemas
from app.core.dependencies import RequestVersion, VersionInRequest
from app.core.errors import MissingUploadFileError
from app.core.schemas import FileType
from app.db.version_repository import VersionRepository, get_version_repository
from app.storage.uploads import Uploads, UploadStorage

log = structlog.get_logger()


class VersionFiles:
    """Works on the files of the version in the request. Each method checks that the user may use the version before it
    reads or changes anything (the check is made once in a request, see `VersionInRequest`)."""

    def __init__(self, version: VersionInRequest, versions: VersionRepository, storage: UploadStorage):
        self._version = version
        self._versions = versions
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
        files = await self._versions.get_version_files(await self._version.checked_id(), types)
        return {file_type: self._for_hintr(file) for file_type, file in files.items()}

    async def get_file(self, file_type: FileType) -> schemas.HintrFile | None:
        return (await self.get_files(file_type)).get(file_type)

    async def record(self, file_type: FileType, file: schemas.VersionFile) -> schemas.HintrFile:
        """Makes a stored file the version's file for this file type. It replaces the old file.

        The file must be on the share already, so that no database row points at a missing file. If it is not, that is a
        mistake in this API and not something the user can fix, so it is an unexpected error and nothing is recorded."""
        version_id = await self._version.checked_id()
        if not await self._storage.exists(file.hash):
            log.error("File recorded before it was stored", stored_name=file.hash, file_type=file_type.value)
            raise MissingUploadFileError(file.hash)
        await self._versions.save_new_hash(file.hash)
        await self._versions.save_version_file(version_id, file_type, file)
        return self._for_hintr(file)

    async def remove(self, file_type: FileType) -> None:
        await self._versions.remove_version_file(await self._version.checked_id(), file_type)

    async def set_all(self, files: Mapping[FileType, schemas.VersionFile | None]) -> None:
        """Replaces all the files of the version. A file must have been uploaded before, by anyone (see
        `VersionRepository.set_files_for_version`).

        The share is not checked here, unlike in `record`. These are the files of a saved project, which the browser sends
        back. A file that was uploaded once but is not on the share now is still set, so that loading a project gives the
        same answer as it always has. The missing file shows up when the file is used."""
        await self._versions.set_files_for_version(await self._version.checked_id(), files)


async def get_version_files(
    version: RequestVersion,
    versions: Annotated[VersionRepository, Depends(get_version_repository)],
    storage: Uploads,
) -> VersionFiles:
    # The version is checked now, before the endpoint does anything
    await version.checked_id()
    return VersionFiles(version, versions, storage)


def get_version_files_when_read(
    version: RequestVersion,
    versions: Annotated[VersionRepository, Depends(get_version_repository)],
    storage: Uploads,
) -> VersionFiles:
    return VersionFiles(version, versions, storage)


Files = Annotated[VersionFiles, Depends(get_version_files)]
FilesWhenRead = Annotated[VersionFiles, Depends(get_version_files_when_read)]
