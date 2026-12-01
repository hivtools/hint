"""Who a request is from, and the proof that a project or version is theirs.

The repositories take an `OwnedProject` or `OwnedVersion`, not a plain id, for anything that reads or changes a user's
project or version, so a project or version that nobody has checked cannot reach the database by mistake.

Only two kinds of code make them: `OwnershipService` (app/services/ownership_service.py), which decides whether a
project or version is the user's, and the repository methods that create a project or version, which give the proof to
its new owner. Do not make them anywhere else (tests aside).
"""

from dataclasses import dataclass

# The user of anyone who has not logged in. The `user` table has a row with this id, and a guest's session has no user
# (`web_session.user_id` is NULL). This is the one name for them.
GUEST_USER = "guest"


@dataclass(frozen=True)
class User:
    id: str
    # For a guest: the versions that the server has given to them. A guest has no projects, so this is the only record
    # of which versions are theirs. It is empty for everyone else.
    guest_version_ids: frozenset[str] = frozenset()

    @property
    def is_guest(self) -> bool:
        return self.id == GUEST_USER


@dataclass(frozen=True)
class OwnedProject:
    """A project of the user who made the request, or one just created for its owner."""

    id: int


@dataclass(frozen=True)
class OwnedVersion:
    """A version the user may use: a version of one of their projects, or a guest's own version, which is in no project
    (`project` is None)."""

    id: str
    project: OwnedProject | None
