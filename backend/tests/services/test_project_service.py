import pytest

from app.core.errors import EmptyBodyError, ProjectDoesNotExistError, UserDoesNotExistError
from app.core.ownership import GUEST_USER, User
from app.core.schemas import FileType, VersionFile
from app.db.models import File
from app.db.project_repository import ProjectRepository
from app.db.user_repository import UserRepository
from app.db.version_repository import VersionRepository
from app.services.ownership_service import OwnershipService
from app.services.project_service import ProjectService
from app.services.users_service import UsersService
from tests.support import OTHER_USER, USER

ME = User(id=USER)
GUEST = User(id=GUEST_USER)
MISSING_EMAIL = "nobody@example.com"


@pytest.fixture
def service(session, ownership) -> ProjectService:
    return ProjectService(
        ProjectRepository(session), VersionRepository(session), UsersService(UserRepository(session)), ownership
    )


@pytest.fixture
def ownership(session) -> OwnershipService:
    return OwnershipService(ProjectRepository(session), VersionRepository(session))


@pytest.fixture
def versions(session) -> VersionRepository:
    return VersionRepository(session)


@pytest.fixture
def projects(session) -> ProjectRepository:
    return ProjectRepository(session)


async def test_create_project_has_a_first_version_and_no_note(ownership, service, projects):
    project = await service.create_project(USER, "p", "a note", True)

    assert (project.name, project.note, project.shared_by, project.is_uploaded) == ("p", None, "", True)
    [version] = project.versions
    assert version.version_number == 1
    [listed] = await service.get_projects(USER)
    assert (listed.id, listed.note) == (project.id, "a note")
    # The new project is the user's
    assert await ownership.find_owned_project(project.id, ME) is not None


async def test_promote_version_copies_it_into_a_new_project(ownership, service, versions, session):
    original = await service.create_project(USER, "original", None, None)
    version = await ownership.find_owned_version(original.versions[0].id, ME)
    assert version is not None
    await service.save_version_state(version, '{"a": 1}')

    promoted = await service.promote_version(USER, version, "promoted", "from original")

    assert promoted.id != original.id
    assert (promoted.name, promoted.is_uploaded) == ("promoted", False)
    [promoted_version] = promoted.versions
    assert (promoted_version.version_number, promoted_version.note) == (1, "from original")
    owned = await ownership.find_owned_version(promoted_version.id, ME)
    assert owned is not None
    assert (await service.get_version_details(owned)).state == '{"a": 1}'


async def test_a_new_version_is_the_next_in_the_parents_project_with_its_state_and_files(
    ownership, service, versions, session
):
    project = await service.create_project(USER, "p", None, None)
    parent = await ownership.find_owned_version(project.versions[0].id, ME)
    assert parent is not None
    await service.save_version_state(parent, '{"a": 1}')
    session.add(File(hash="h1"))
    await session.flush()
    pjnz = VersionFile(hash="h1", filename="a.pjnz", from_adr=False, resource_url=None)
    await versions.set_files_for_version(parent, {FileType.PJNZ: pjnz})

    version = await service.new_version(parent, "a note")

    assert (version.version_number, version.note) == (2, "a note")
    owned = await ownership.find_owned_version(version.id, ME)
    assert owned is not None
    assert owned.project == parent.project
    details = await service.get_version_details(owned)
    assert (details.state, details.files) == ('{"a": 1}', {FileType.PJNZ: pjnz})


async def test_an_empty_state_is_refused(ownership, service, versions):
    project = await service.create_project(USER, "p", None, None)
    version = await ownership.find_owned_version(project.versions[0].id, ME)
    assert version is not None

    with pytest.raises(EmptyBodyError):
        await service.save_version_state(version, "")


async def test_a_guest_version_is_in_no_project(service, versions):
    version = await service.new_guest_version()

    assert version.version_number == 1
    assert await versions.get_owner(version.id) is None


async def test_the_current_project_is_the_project_of_the_users_version(service):
    project = await service.create_project(USER, "p", None, None)
    version_id = project.versions[0].id

    current = await service.get_current_project(ME, version_id)

    assert current.project is not None
    assert (current.project.id, current.version) == (project.id, project.versions[0])


@pytest.mark.parametrize("version_id", [None, "no-such-version"])
async def test_no_current_project_without_a_version_of_the_user(service, version_id):
    current = await service.get_current_project(ME, version_id)
    assert (current.project, current.version) == (None, None)


async def test_no_current_project_for_someone_elses_version(service):
    project = await service.create_project(OTHER_USER, "p", None, None)

    current = await service.get_current_project(ME, project.versions[0].id)

    assert (current.project, current.version) == (None, None)


async def test_clone_gives_each_user_a_copy_of_every_version(ownership, service, projects, versions):
    project = await service.create_project(USER, "p", None, None)
    first = await ownership.find_owned_version(project.versions[0].id, ME)
    assert first is not None
    await service.new_version(first, "second")
    await service.delete_version(first)
    owned = await ownership.find_owned_project(project.id, ME)
    assert owned is not None

    await service.clone_project_to_user(USER, owned, [OTHER_USER])

    [copy] = await service.get_projects(OTHER_USER)
    assert (copy.name, copy.shared_by) == ("p", USER)
    # The deleted version is copied too, and is not deleted in the copy
    assert sorted((v.version_number, v.note) for v in copy.versions) == [(1, None), (2, None)]


async def test_clone_to_a_user_that_does_not_exist_copies_nothing(ownership, service, projects):
    project = await service.create_project(USER, "p", None, None)
    owned = await ownership.find_owned_project(project.id, ME)
    assert owned is not None

    with pytest.raises(UserDoesNotExistError):
        await service.clone_project_to_user(USER, owned, [OTHER_USER, MISSING_EMAIL])

    assert await service.get_projects(OTHER_USER) == []


async def test_copy_to_support_user(service):
    project = await service.create_project(USER, "p", None, None)

    await service.copy_to_support_user(ME, project.id, OTHER_USER)

    [copy] = await service.get_projects(OTHER_USER)
    assert (copy.name, copy.shared_by) == ("p", USER)


async def test_copy_to_support_user_looks_up_the_support_user_before_the_project(service):
    someone_elses = await service.create_project(OTHER_USER, "p", None, None)

    with pytest.raises(UserDoesNotExistError):
        await service.copy_to_support_user(ME, someone_elses.id, MISSING_EMAIL)


@pytest.mark.parametrize("user", [ME, GUEST])
async def test_copy_to_support_user_only_copies_the_users_own_project(service, user):
    someone_elses = await service.create_project(OTHER_USER, "p", None, None)

    with pytest.raises(ProjectDoesNotExistError):
        await service.copy_to_support_user(user, someone_elses.id, OTHER_USER)
    with pytest.raises(ProjectDoesNotExistError):
        await service.copy_to_support_user(user, 123456, OTHER_USER)
