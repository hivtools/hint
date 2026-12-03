"""Which projects and versions a user may use (app/services/ownership_service.py), through its own interface."""

import pytest

from app.core.errors import InvalidVersionError, LoginRequiredError, ProjectDoesNotExistError, VersionDoesNotExistError
from app.core.ownership import GUEST_USER, OwnedProject, OwnedVersion, User
from app.db.project_repository import ProjectRepository
from app.db.version_repository import VersionRepository
from app.services.ownership_service import OwnershipService
from tests.support import OTHER_USER, USER

ME = User(id=USER)
SOMEONE_ELSE = User(id=OTHER_USER)
GUEST = User(id=GUEST_USER)


@pytest.fixture
def ownership(session) -> OwnershipService:
    return OwnershipService(ProjectRepository(session), VersionRepository(session))


@pytest.fixture
async def my_version(session) -> OwnedVersion:
    """The first version of a project of USER."""
    project = await ProjectRepository(session).save_new_project(USER, "p")
    return await VersionRepository(session).save_version(project)


@pytest.fixture
async def guest_version_id(session) -> str:
    return (await VersionRepository(session).save_version(None)).id


async def test_a_users_project_is_theirs(ownership, my_version):
    assert await ownership.find_owned_project(my_version.project.id, ME) == my_version.project
    assert await ownership.owned_project(my_version.project.id, ME) == my_version.project


@pytest.mark.parametrize("user", [SOMEONE_ELSE, GUEST])
async def test_a_project_of_someone_else_is_not(ownership, my_version, user):
    assert await ownership.find_owned_project(my_version.project.id, user) is None
    with pytest.raises(ProjectDoesNotExistError):
        await ownership.owned_project(my_version.project.id, user)


async def test_a_project_that_does_not_exist_is_nobodys(ownership):
    assert await ownership.find_owned_project(12345, ME) is None
    with pytest.raises(ProjectDoesNotExistError):
        await ownership.owned_project(12345, ME)


async def test_a_version_of_a_users_project_is_theirs(ownership, my_version):
    assert await ownership.find_owned_version(my_version.id, ME) == my_version
    assert await ownership.owned_version(my_version.project.id, my_version.id, ME) == my_version


async def test_a_version_of_someone_elses_project_is_not(ownership, my_version):
    assert await ownership.find_owned_version(my_version.id, SOMEONE_ELSE) is None
    with pytest.raises(VersionDoesNotExistError):
        await ownership.owned_version(my_version.project.id, my_version.id, SOMEONE_ELSE)


async def test_a_version_must_be_in_the_project_named_with_it(ownership, my_version, session):
    other_project = await ProjectRepository(session).save_new_project(USER, "q")
    with pytest.raises(VersionDoesNotExistError):
        await ownership.owned_version(other_project.id, my_version.id, ME)


async def test_a_guests_version_is_nobodys_project_version(ownership, guest_version_id):
    assert await ownership.find_owned_version(guest_version_id, ME) is None
    with pytest.raises(VersionDoesNotExistError):
        await ownership.owned_version(1, guest_version_id, ME)


async def test_the_current_version_of_a_user_is_a_version_of_their_project(ownership, my_version):
    assert await ownership.current_version(ME, my_version.id) == my_version


@pytest.mark.parametrize("version_id", [None, "", "no-such-version"])
@pytest.mark.parametrize("user", [ME, GUEST])
async def test_no_version_or_a_version_that_does_not_exist_is_invalid(ownership, user, version_id):
    with pytest.raises(InvalidVersionError):
        await ownership.current_version(user, version_id)


async def test_a_user_may_not_work_on_a_version_of_someone_elses_project(ownership, my_version):
    with pytest.raises(InvalidVersionError):
        await ownership.current_version(SOMEONE_ELSE, my_version.id)


async def test_a_guest_may_work_on_a_version_the_server_gave_to_them(ownership):
    guest = User(id=GUEST_USER, guest_version_ids=frozenset({"g1", "g2"}))
    assert await ownership.current_version(guest, "g2") == OwnedVersion(id="g2", project=None)


@pytest.mark.parametrize("given", [frozenset({"g1", "g2"}), frozenset()])
async def test_a_guest_may_not_work_on_a_version_the_server_did_not_give_to_them(ownership, given):
    with pytest.raises(InvalidVersionError):
        await ownership.current_version(User(id=GUEST_USER, guest_version_ids=given), "g3")


async def test_a_guest_with_a_version_of_a_project_must_log_in(ownership, my_version):
    # A user whose login has ended: the Vue app sends them to the login page and keeps the tab's project (R6)
    with pytest.raises(LoginRequiredError):
        await ownership.current_version(User(id=GUEST_USER, guest_version_ids=frozenset({"g1"})), my_version.id)


async def test_a_logged_in_user_may_not_work_on_a_guests_version(ownership, guest_version_id):
    # A guest's version is in no project, so it is nobody's, even if the user's session once had it as a guest
    user = User(id=USER, guest_version_ids=frozenset({guest_version_id}))
    with pytest.raises(InvalidVersionError):
        await ownership.current_version(user, guest_version_id)


async def test_the_proof_names_the_project(ownership, my_version):
    owned = await ownership.current_version(ME, my_version.id)
    assert owned.project == OwnedProject(id=my_version.project.id)
