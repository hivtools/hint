"""Proof that the user may use a project or version.

The repositories take these, not plain ids, for anything that reads or changes a user's project or version, so a
project or version that nobody has checked cannot reach the database by mistake.

Only two kinds of code make them: the ownership checks in app/core/dependencies.py, and the repository methods that
create a project or version, which give the proof to its new owner. Do not make them anywhere else (tests aside).
"""

from dataclasses import dataclass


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
