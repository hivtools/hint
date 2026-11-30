"""Taking in an input file for the version in a request: checking it, storing it, recording it and validating it.

Each file type has a row in `INPUT_FILE_TYPES` (app/services/file_types.py), which says all that this API knows
about the type: its URL, the extensions that hintr accepts and the size limit of an upload.

`InputFileService.save` is the one way a new file becomes a version's file. An upload and an import from ADR
(`app/services/adr_imports.py`) call it. An import also calls
`refuse_wrong_extension` before it downloads the file, so that a file of the wrong type is not downloaded.

The rule that matters most: the version's file changes even when the user sees an error. The Vue app takes the old
file off the screen as soon as an upload starts, so a refused file takes the old file off the version too, and a new
file that is not valid stays the version's file while the user sees why. hintr's validation is hintr's answer, success
or failure, passed on as it is (a pass-through, which is an answer like any other, so the changes are kept). The errors
of this module that come after a change are raised with `keeping_changes()`, so that the change is committed with them.
"""

import re
from typing import IO, Annotated

from fastapi import Depends

from app.clients.hintr_client import Hintr, HintrClient
from app.core import schemas
from app.core.errors import EmptyFileNameError, InvalidFileExtensionError, MissingShapeFileError
from app.core.responses import HintResponse
from app.core.schemas import FileType
from app.services.file_types import INPUT_FILE_TYPES, InputFileType
from app.services.version_files import Files, VersionFiles
from app.storage.uploads import Uploads, UploadStorage, file_extension


def _wrong_extension(spec: InputFileType, filename: str) -> InvalidFileExtensionError | None:
    """The error for a file of another kind than the type, or None if the extension is a good one. It is what hintr sees in
    the name of the stored file, which is the text after the last dot (and only letters and digits, as R's
    `tools::file_ext` has it)."""
    extension = file_extension(filename)
    if extension.lower() in (allowed.lower() for allowed in spec.extensions):
        return None
    return InvalidFileExtensionError(
        list(spec.extensions), extension if re.fullmatch("[A-Za-z0-9]+", extension) else ""
    )


class InputFileService:
    """The input files of the version in the request, as hintr validates them.

    `save` and `validate` return hintr's validation, success or failure, to pass on to the browser as it is. The errors
    that this API finds itself are raised.
    """

    def __init__(self, files: VersionFiles, storage: UploadStorage, hintr: HintrClient):
        self._files = files
        self._storage = storage
        self._hintr = hintr

    async def refuse_wrong_extension(self, file_type: FileType, filename: str) -> None:
        """Raises `InvalidFileExtensionError` for a file whose name has an extension that the type does not have. Check
        this before the file is received, written or downloaded.

        A refused file is not written, and the version's file of this type is taken off: the Vue app has already taken it
        off the screen when the upload or import started. The error keeps that change.
        """
        refused = _wrong_extension(INPUT_FILE_TYPES[file_type], filename)
        if refused is None:
            return
        await self._files.remove(file_type)
        raise refused.keeping_changes()

    async def save(
        self,
        file_type: FileType,
        source: IO[bytes],
        filename: str,
        resource_url: str | None = None,
    ) -> HintResponse:
        """Makes the file the version's file of this type, in place of the old one, and asks hintr to validate it.

        - A file with no name is refused (400).
        - A name with an extension that the type does not have is refused (see `refuse_wrong_extension`).
        - Otherwise the file is written to the share, then recorded, so no database row points at a missing file. The
          version keeps it even if it is not valid.

        The source must support `seek` (see `UploadStorage.save`). A file imported from ADR has a `resource_url`: its link
        on ADR, which can be empty (see `AdrClient.resource_url`). The version records it as from ADR. An upload has none.
        """
        if not filename:
            raise EmptyFileNameError()
        await self.refuse_wrong_extension(file_type, filename)
        stored_name = await self._storage.save(source, filename)
        saved = await self._files.record(
            file_type,
            schemas.VersionFile(
                hash=stored_name, filename=filename, from_adr=resource_url is not None, resource_url=resource_url
            ),
        )
        return await self._validate(file_type, saved)

    async def validate(self, file_type: FileType) -> HintResponse:
        """Asks hintr to validate the version's file of this type again. Only hintr can read what is in a file. A
        success with null data if the version has no file of this type."""
        file = await self._files.get_file(file_type)
        if file is None:
            return HintResponse.success(None)
        return await self._validate(file_type, file)

    async def _validate(self, file_type: FileType, file: schemas.HintrFile) -> HintResponse:
        if INPUT_FILE_TYPES[file_type].is_baseline:
            return await self._hintr.validate_baseline_individual(file_type, file)
        # So the version must have a shape file before the user adds any of the other files
        shape = await self._files.get_file(FileType.SHAPE)
        if shape is None:
            # In `save`, the version keeps the new file all the same (see the top of this module)
            raise MissingShapeFileError().keeping_changes()
        return await self._hintr.validate_survey_and_programme(file_type, file, shape.path)


def get_input_file_service(files: Files, storage: Uploads, hintr: Hintr) -> InputFileService:
    return InputFileService(files, storage, hintr)


InputFiles = Annotated[InputFileService, Depends(get_input_file_service)]
