"""`current_version_id`: the version a request works on is only used if the user may use it.

The endpoints that work on the files of a version use it, through `VersionFiles` (app/services/version_files.py): the
input files, the model, the downloads, the review of the inputs and the ADR endpoints that use the version's files. The
rules are tested on `OwnershipService` (tests/services/test_ownership_service.py). This checks the answers a browser
gets, on one of those endpoints: the check comes before anything else, so hintr is not called.
"""

from app.db.database import create_db_session_factory
from app.db.version_repository import VersionRepository
from tests.api.helpers import assert_failure, create_project, make_client
from tests.support import OTHER_USER

ON_A_VERSION = "/baseline/validate"


async def test_a_version_the_user_may_not_use_is_403_invalid_version(api, hintr):
    version_id = (await create_project(api))["versions"][0]["id"]
    async with make_client(OTHER_USER, version_id) as someone_else:
        r = await someone_else.get(ON_A_VERSION)
    assert r.json() == {
        "data": {},
        "errors": [{"error": "INVALID_VERSION", "detail": "The version cannot be used by this user."}],
        "status": "failure",
    }
    assert r.status_code == 403
    assert hintr.calls == []


async def test_no_version_is_403_invalid_version(api, hintr):
    r = await api.get(ON_A_VERSION)
    assert r.status_code == 403
    assert r.json()["errors"][0]["error"] == "INVALID_VERSION"


async def test_a_logged_in_user_may_not_use_a_version_just_because_a_guest_header_names_it(api, engine, hintr):
    # A guest's version is in no project, so it is nobody's
    async with create_db_session_factory(engine)() as db_session, db_session.begin():
        g1 = (await VersionRepository(db_session).save_version(None)).id
    async with make_client(OTHER_USER, g1, guest_versions=[g1]) as client:
        r = await client.get(ON_A_VERSION)
    assert r.json()["errors"][0]["error"] == "INVALID_VERSION"


async def test_a_guest_with_a_version_of_a_project_is_asked_to_log_in(api, hintr):
    # A user whose session has ended: the Vue app sends them to the login page and keeps the tab's project (R6)
    version_id = (await create_project(api))["versions"][0]["id"]
    async with make_client("guest", version_id, guest_versions=["g1"]) as guest:
        r = await guest.get(ON_A_VERSION)
    assert_failure(r, 401, "Login required")
    assert hintr.calls == []


async def test_the_errors_are_translated(api, hintr):
    version_id = (await create_project(api))["versions"][0]["id"]
    french = {"Accept-Language": "fr"}
    async with make_client(OTHER_USER, version_id) as someone_else:
        r = await someone_else.get(ON_A_VERSION, headers=french)
    assert r.json()["errors"][0]["detail"] == "Cet utilisateur ne peut pas utiliser cette version."
    async with make_client("guest", version_id, guest_versions=["g1"]) as guest:
        r = await guest.get(ON_A_VERSION, headers=french)
    assert r.json()["errors"][0]["detail"] == "Connexion requise"
