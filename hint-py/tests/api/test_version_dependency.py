"""`current_version_id`: the version a request works on is only used if the user may use it. And `VersionInRequest`,
which makes the same check only when the endpoint asks for the version.

The endpoints that work on the files of a version use them, through `VersionFiles` (app/services/version_files.py): the
input files, the model, the downloads, the review of the inputs and the ADR endpoints that use the version's files.
These are tested on routes of a test-only app, on the same database as the real app.
"""

from collections.abc import AsyncIterator
from typing import Annotated

import pytest
import pytest_asyncio
from fastapi import Depends, FastAPI
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.dependencies import RequestVersion, current_version_id
from app.core.errors import register_error_handlers
from app.db.database import create_db_session_factory
from app.db.version_repository import VersionRepository
from tests.api.helpers import create_project, make_client
from tests.support import OTHER_USER, USER

INVALID_VERSION = {
    "data": {},
    "errors": [{"error": "INVALID_VERSION", "detail": "The version cannot be used by this user."}],
    "status": "failure",
}


@pytest_asyncio.fixture
async def version_app(engine: AsyncEngine) -> AsyncIterator[FastAPI]:
    app = FastAPI()
    app.state.db_session_factory = create_db_session_factory(engine)
    register_error_handlers(app)

    @app.get("/on-a-version")
    async def on_a_version(version_id: Annotated[str, Depends(current_version_id)]):
        return {"version_id": version_id}

    @app.get("/maybe-on-a-version")
    async def maybe_on_a_version(version: RequestVersion, read: bool = False):
        if not read:
            return {"version_id": None}
        # Asked twice, to show that it is the same answer
        first = await version.checked_id()
        assert await version.checked_id() == first
        return {"version_id": first}

    yield app


def client_of(app: FastAPI, user: str, version_id: str | None = None, guest_versions: str | None = None):
    versions = [v.strip() for v in guest_versions.split(",") if v.strip()] if guest_versions else []
    return make_client(user, version_id, guest_versions=versions, to=app)


async def test_a_user_may_use_a_version_of_their_project(api, version_app):
    version_id = (await create_project(api))["versions"][0]["id"]
    async with client_of(version_app, USER, version_id) as client:
        r = await client.get("/on-a-version")
    assert r.status_code == 200
    assert r.json() == {"version_id": version_id}


async def test_a_user_may_not_use_a_version_of_somebody_elses_project(api, version_app):
    version_id = (await create_project(api))["versions"][0]["id"]
    async with client_of(version_app, OTHER_USER, version_id) as client:
        r = await client.get("/on-a-version")
    assert r.status_code == 403
    assert r.json() == INVALID_VERSION


async def test_a_user_may_not_use_a_version_that_does_not_exist(version_app):
    async with client_of(version_app, USER, "no-such-version") as client:
        r = await client.get("/on-a-version")
    assert r.status_code == 403
    assert r.json() == INVALID_VERSION


@pytest.mark.parametrize("user", [USER, "guest"])
async def test_no_version_at_all_is_refused(version_app, user):
    async with client_of(version_app, user) as client:
        assert (await client.get("/on-a-version")).json() == INVALID_VERSION
    async with client_of(version_app, user, "") as client:
        assert (await client.get("/on-a-version")).json() == INVALID_VERSION


async def test_a_guest_may_use_a_version_the_server_gave_to_them(version_app):
    async with client_of(version_app, "guest", "g2", guest_versions="g1,g2") as client:
        r = await client.get("/on-a-version")
    assert r.status_code == 200
    assert r.json() == {"version_id": "g2"}


async def test_a_guest_may_not_use_a_version_the_server_did_not_give_to_them(version_app):
    async with client_of(version_app, "guest", "g3", guest_versions="g1,g2") as client:
        assert (await client.get("/on-a-version")).json() == INVALID_VERSION
    async with client_of(version_app, "guest", "g1") as client:
        assert (await client.get("/on-a-version")).json() == INVALID_VERSION


async def test_a_guest_with_a_version_of_a_project_is_asked_to_log_in(api, version_app):
    # A user whose session has ended: the Vue app sends them to the login page and keeps the tab's project (R6)
    version_id = (await create_project(api))["versions"][0]["id"]
    async with client_of(version_app, "guest", version_id, guest_versions="g1") as client:
        r = await client.get("/on-a-version")
    assert r.status_code == 401
    assert r.json()["errors"] == [{"error": "OTHER_ERROR", "detail": "Login required"}]


async def test_a_logged_in_user_may_not_use_a_version_just_because_a_guest_header_names_it(version_app, engine):
    # A guest's version is in no project, so it is nobody's
    async with create_db_session_factory(engine)() as db_session, db_session.begin():
        await VersionRepository(db_session).save_version("g1", None)
    async with client_of(version_app, USER, "g1", guest_versions="g1") as client:
        assert (await client.get("/on-a-version")).json() == INVALID_VERSION


async def test_the_error_is_translated(version_app):
    async with client_of(version_app, USER, "no-such-version") as client:
        r = await client.get("/on-a-version", headers={"Accept-Language": "fr"})
    assert r.json()["errors"][0]["detail"] == "Cet utilisateur ne peut pas utiliser cette version."


# ---- VersionInRequest


async def test_a_version_that_is_not_asked_for_is_not_needed(version_app):
    async with client_of(version_app, USER) as client:
        r = await client.get("/maybe-on-a-version")
    assert r.json() == {"version_id": None}


async def test_a_version_that_is_asked_for_is_checked_as_current_version_id_checks_it(api, version_app):
    version_id = (await create_project(api))["versions"][0]["id"]
    async with client_of(version_app, USER, version_id) as client:
        assert (await client.get("/maybe-on-a-version?read=true")).json() == {"version_id": version_id}
    async with client_of(version_app, OTHER_USER, version_id) as client:
        r = await client.get("/maybe-on-a-version?read=true")
    assert r.status_code == 403
    assert r.json() == INVALID_VERSION
    async with client_of(version_app, USER) as client:
        assert (await client.get("/maybe-on-a-version?read=true")).json() == INVALID_VERSION
