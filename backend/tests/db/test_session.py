from typing import Annotated

import httpx2
import pytest
from fastapi import Depends, FastAPI, HTTPException
from sqlalchemy import event, select, text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.errors import InvalidEmailError, register_error_handlers
from app.core.responses import HintResponse
from app.core.schemas import FileType, VersionFile
from app.db import models
from app.db.database import DbSession, create_db_session_factory, get_db_session
from app.db.models import Base
from app.db.project_repository import ProjectRepository, get_project_repository
from app.db.version_repository import VersionRepository
from app.services.version_files import VersionFiles
from app.storage.uploads import UploadStorage
from tests.support import USER


@pytest.fixture
async def app_and_events():
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    events: list[str] = []
    event.listen(engine.sync_engine, "commit", lambda _conn: events.append("commit"))
    event.listen(engine.sync_engine, "rollback", lambda _conn: events.append("rollback"))

    app = FastAPI()
    app.state.db_session_factory = create_db_session_factory(engine)

    @app.middleware("http")
    async def record_response(request, call_next):
        response = await call_next(request)
        events.append("response")
        return response

    @app.post("/projects")
    async def create(repo: Annotated[ProjectRepository, Depends(get_project_repository)]):
        return {"id": (await repo.save_new_project("u", "p")).id}

    @app.post("/fails")
    async def fails(repo: Annotated[ProjectRepository, Depends(get_project_repository)]):
        await repo.save_new_project("u", "p")
        raise HTTPException(status_code=409)

    yield app, engine, events
    await engine.dispose()


async def count_projects(engine) -> int:
    async with engine.connect() as conn:
        return (await conn.execute(text("select count(*) from project"))).scalar_one()


async def test_changes_are_committed_before_the_response_is_sent(app_and_events):
    app, engine, events = app_and_events
    async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url="http://test") as client:
        r = await client.post("/projects")

    assert r.status_code == 200
    assert events == ["commit", "response"]
    assert await count_projects(engine) == 1


async def test_changes_are_rolled_back_if_the_endpoint_fails(app_and_events):
    app, engine, events = app_and_events
    async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url="http://test") as client:
        r = await client.post("/fails")

    assert r.status_code == 409
    assert "commit" not in events
    assert await count_projects(engine) == 0


def test_db_session_uses_get_db_session():
    # Guards against the dependency being replaced without the commit timing above being thought about
    from app.db.database import DbSession

    assert DbSession.__metadata__[0].dependency is get_db_session


# ------------------------------------------------------------------------------------ what an error rolls back
# These run on the database of the other tests: in memory SQLite, or Postgres if HINT_TEST_DB_URL is set.
STORED_NAME = "ABC123.pjnz"


@pytest.fixture
async def app_with_errors(engine, tmp_path):
    async with create_db_session_factory(engine)() as db_session, db_session.begin():
        project = await ProjectRepository(db_session).save_new_project(USER, "p")
        version = await VersionRepository(db_session).save_version(project)
    (tmp_path / STORED_NAME).write_bytes(b"pjnz")

    app = FastAPI()
    app.state.db_session_factory = create_db_session_factory(engine)
    register_error_handlers(app)

    def files(db_session: DbSession) -> VersionFiles:
        return VersionFiles(version, db_session, UploadStorage(str(tmp_path)))

    @app.post("/refused")
    async def refused(projects: Annotated[ProjectRepository, Depends(get_project_repository)]):
        await projects.save_new_project(USER, "refused")
        raise InvalidEmailError

    @app.post("/answered")
    async def answered(projects: Annotated[ProjectRepository, Depends(get_project_repository)]):
        await projects.save_new_project(USER, "answered")
        return HintResponse.failure(400, "An answer, not an error").response()

    @app.post("/unexpected")
    async def unexpected(projects: Annotated[ProjectRepository, Depends(get_project_repository)]):
        await projects.save_new_project(USER, "unexpected")
        msg = "Something that should not happen"
        raise RuntimeError(msg)

    @app.post("/record-then-fail")
    async def record_then_fail(
        version_files: Annotated[VersionFiles, Depends(files)],
        projects: Annotated[ProjectRepository, Depends(get_project_repository)],
    ):
        await version_files.record(
            FileType.PJNZ, VersionFile(hash=STORED_NAME, filename="a.pjnz", from_adr=False, resource_url=None)
        )
        await projects.save_new_project(USER, "after the file")
        raise InvalidEmailError

    @app.post("/remove-then-fail")
    async def remove_then_fail(
        version_files: Annotated[VersionFiles, Depends(files)],
        projects: Annotated[ProjectRepository, Depends(get_project_repository)],
    ):
        await version_files.remove(FileType.PJNZ)
        await projects.save_new_project(USER, "after the file")
        raise InvalidEmailError

    return app


async def post(app: FastAPI, path: str) -> httpx2.Response:
    transport = httpx2.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx2.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.post(path)


async def project_names(engine) -> list[str]:
    async with engine.connect() as conn:
        return list((await conn.execute(text("select name from project order by name"))).scalars())


async def pjnz_of_the_version(engine) -> str | None:
    """The PJNZ file of the only version there is."""
    async with create_db_session_factory(engine)() as db_session:
        return await db_session.scalar(select(models.VersionFile.hash).where(models.VersionFile.type == FileType.PJNZ))


async def test_a_raised_error_rolls_back_the_changes(app_with_errors, engine):
    r = await post(app_with_errors, "/refused")

    assert r.status_code == 400
    assert await project_names(engine) == ["p"]


async def test_an_unexpected_error_rolls_back_the_changes(app_with_errors, engine):
    r = await post(app_with_errors, "/unexpected")

    assert r.status_code == 500
    assert await project_names(engine) == ["p"]


async def test_a_returned_answer_commits_the_changes_even_if_it_is_a_failure(app_with_errors, engine):
    r = await post(app_with_errors, "/answered")

    assert r.status_code == 400
    assert await project_names(engine) == ["answered", "p"]


async def test_a_recorded_file_stays_when_the_request_then_fails(app_with_errors, engine):
    r = await post(app_with_errors, "/record-then-fail")

    assert r.status_code == 400
    assert await pjnz_of_the_version(engine) == STORED_NAME
    # What the request did after the file is rolled back as usual
    assert await project_names(engine) == ["p"]


async def test_a_removed_file_stays_removed_when_the_request_then_fails(app_with_errors, engine):
    assert (await post(app_with_errors, "/record-then-fail")).status_code == 400
    assert await pjnz_of_the_version(engine) == STORED_NAME

    r = await post(app_with_errors, "/remove-then-fail")

    assert r.status_code == 400
    assert await pjnz_of_the_version(engine) is None
    assert await project_names(engine) == ["p"]
