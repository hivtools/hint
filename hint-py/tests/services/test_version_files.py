import io

import pytest
from sqlalchemy import select

from app.core.errors import MissingUploadFileError
from app.core.schemas import FileType, VersionFile
from app.db.models import File
from app.db.project_repository import ProjectRepository
from app.db.user_repository import UserRepository
from app.db.version_repository import VersionRepository
from app.services.project_service import ProjectService
from app.services.version_files import VersionFiles
from app.storage.uploads import UploadStorage
from tests.support import USER


@pytest.fixture
async def version_id(session) -> str:
    service = ProjectService(ProjectRepository(session), VersionRepository(session), UserRepository(session))
    return (await service.create_project(USER, "p", None, None)).versions[0].id


@pytest.fixture
def storage(tmp_path) -> UploadStorage:
    return UploadStorage(str(tmp_path))


async def test_a_stored_file_is_recorded_and_hintr_is_told_where_it_is(session, version_id, storage, tmp_path):
    name = await storage.save(io.BytesIO(b"abc"), "a.PJNZ")
    files = VersionFiles(version_id, VersionRepository(session), storage)

    hintr_file = await files.record(FileType.PJNZ, VersionFile(hash=name, filename="a.PJNZ", from_adr=False))

    assert hintr_file.path == f"{tmp_path}/{name}"
    assert (await files.get_file(FileType.PJNZ)) == hintr_file


async def test_a_file_that_is_not_stored_is_not_recorded(session, version_id, storage):
    files = VersionFiles(version_id, VersionRepository(session), storage)

    with pytest.raises(MissingUploadFileError):
        await files.record(FileType.PJNZ, VersionFile(hash="ABC.PJNZ", filename="a.PJNZ", from_adr=False))

    assert await files.get_file(FileType.PJNZ) is None
    assert "ABC.PJNZ" not in list(await session.scalars(select(File.hash)))
