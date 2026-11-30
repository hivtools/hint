"""The calls to hintr that are made from the files of the version in the request.

hintr reads the input files from the uploads share, so each of these calls tells hintr which of the version's files to
use. This module is the one place that says which files each call needs, so a caller asks for the call and does not
know about file types. How each body is written is in `app/clients/hintr_client.py`.

The version is checked only when its files are first looked up (see `FilesWhenRead`). So a request that turns out not
to need them, such as a download that adds no file, needs no version. A request that does read them is refused, as
before, if the user may not use the version, and then hintr is not called.

The calls to hintr that need no files of the version (the status of a task, a calibration of a fit that hintr has
already) use `HintrClient` directly.
"""

from collections.abc import Mapping
from typing import Annotated, Any

from fastapi import Depends, Header

from app.clients.hintr_client import BASELINE_TYPES, Hintr, HintrClient
from app.clients.responses import HintResponse
from app.core import schemas
from app.core.errors import MissingShapeFileError, UnknownInputTimeSeriesTypeError, UnknownReviewInputFileTypeError
from app.core.schemas import FileType, ModelOptions
from app.services.file_types import INPUT_FILE_TYPES
from app.services.version_files import FilesWhenRead, VersionFiles

# What the options form is made from
OPTIONS_FORM_FILES = (FileType.SHAPE, FileType.SURVEY, FileType.PROGRAMME, FileType.ANC)

# What a fit is made from. Validating the options uses the same files, so that it checks what the fit will use.
MODEL_FIT_FILES = (
    FileType.ANC,
    FileType.PJNZ,
    FileType.POPULATION,
    FileType.PROGRAMME,
    FileType.SHAPE,
    FileType.SURVEY,
)

# The time series of each type is drawn with these other files too
TIME_SERIES_FILES = {
    FileType.ANC: (FileType.ANC, FileType.SHAPE),
    FileType.PROGRAMME: (FileType.PROGRAMME, FileType.SHAPE, FileType.PJNZ),
}

# The files that the input comparison chart is made from
INPUT_COMPARISON_FILES = (FileType.SHAPE, FileType.PJNZ, FileType.ANC, FileType.PROGRAMME)

# The types that the metadata of the review inputs can be asked for
REVIEW_TYPES = frozenset({FileType.ANC, FileType.PROGRAMME, FileType.SURVEY, FileType.SHAPE})

# The downloads that hint adds the version's VMMC file to. The others are made from the calibration alone.
DOWNLOADS_WITH_VMMC = frozenset({"spectrum", "datapack"})


class VersionHintrService:
    """The calls to hintr for the version in the request. Each one looks up the files it needs and returns hintr's
    answer."""

    def __init__(self, files: VersionFiles, hintr: HintrClient, accept_language: str | None):
        self._files = files
        self._hintr = hintr
        self._accept_language = accept_language

    # ---- Model

    async def model_options(self) -> HintResponse:
        """The form of the model options, which hintr makes from the inputs."""
        return await self._hintr.model_options(await self._files.get_files(*OPTIONS_FORM_FILES))

    async def validate_model_options(self, options: ModelOptions) -> HintResponse:
        return await self._hintr.validate_model_options(options, await self._files.get_files(*MODEL_FIT_FILES))

    async def run_model(self, options: ModelOptions) -> HintResponse:
        return await self._hintr.run_model(options, await self._files.get_files(*MODEL_FIT_FILES))

    # ---- Review inputs

    async def input_time_series(self, series_type: str) -> HintResponse:
        """The time series of ANC or programme data. The type can be in any case ("ANC" and "anc" are the same). Any
        other type is refused before the version is looked at."""
        try:
            file_type = FileType(series_type.lower())
            wanted = TIME_SERIES_FILES[file_type]
        except ValueError, KeyError:
            raise UnknownInputTimeSeriesTypeError() from None
        return await self._hintr.input_time_series(file_type, await self._files.get_files(*wanted))

    async def input_comparison(self) -> HintResponse:
        return await self._hintr.input_comparison(await self._files.get_files(*INPUT_COMPARISON_FILES))

    async def input_population(self) -> HintResponse:
        return await self._hintr.input_population(await self._files.get_files(FileType.POPULATION))

    async def review_input_metadata(self, iso3: str, types: list[str]) -> HintResponse:
        """The metadata of these types of file. Each type, in the case it was asked for in, is sent with its file, or
        with null if the version has none. A type that is not a review type is refused before the version is looked
        at."""
        wanted = {}
        for name in types:
            try:
                file_type = FileType(name.lower())
            except ValueError:
                raise UnknownReviewInputFileTypeError() from None
            if file_type not in REVIEW_TYPES:
                raise UnknownReviewInputFileTypeError()
            wanted[name] = file_type
        found = await self._files.get_files(*wanted.values())
        return await self._hintr.review_input_metadata(iso3, {name: found.get(t) for name, t in wanted.items()})

    # ---- Input files

    async def validate_input_file(self, file_type: FileType, file: schemas.HintrFile) -> HintResponse:
        """Validates one input file. A baseline file is validated on its own. The others are validated against the
        version's shape file, so the version must have a shape file before the user adds any of them.

        No shape file is answered and not raised, as the caller has just recorded the file and must keep it (see
        `app/services/input_file_service.py`)."""
        if INPUT_FILE_TYPES[file_type].is_baseline:
            return await self._hintr.validate_baseline_individual(file_type, file)
        shape = await self._files.get_file(FileType.SHAPE)
        if shape is None:
            return MissingShapeFileError().hint_response(self._accept_language)
        return await self._hintr.validate_survey_and_programme(file_type, file, shape.path)

    async def validate_baseline(self) -> HintResponse:
        """Validates the baseline files against each other."""
        return await self._hintr.validate_baseline_combined(await self._files.get_files(*BASELINE_TYPES))

    # ---- Downloads

    async def submit_download(self, download_type: str, task_id: str, body: Mapping[str, Any] | None) -> HintResponse:
        """Queues a download of the outputs of a calibration. The body is what the browser sends (the state, notes and
        iso3). For some types hint adds the version's VMMC file. Only these types look at the version."""
        payload = dict(body or {})
        if download_type in DOWNLOADS_WITH_VMMC:
            # Only ever the version's own file: one in the browser's body is dropped if the version has none
            vmmc = await self._files.get_file(FileType.VMMC)
            if vmmc is None:
                payload.pop("vmmc", None)
            else:
                payload["vmmc"] = vmmc
        return await self._hintr.submit_download(download_type, task_id, payload)


def get_version_hintr_service(
    files: FilesWhenRead, hintr: Hintr, accept_language: Annotated[str | None, Header()] = None
) -> VersionHintrService:
    return VersionHintrService(files, hintr, accept_language)


VersionHintr = Annotated[VersionHintrService, Depends(get_version_hintr_service)]
