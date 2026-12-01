"""Who is making the request, and which projects and versions they may use, for the endpoints to depend on.

This is only the FastAPI wiring. The user comes from the session cookie (app/core/session_cookie.py): a logged in user,
or the guest user for anyone else. Whether a project or version is the user's is decided in `OwnershipService`
(app/services/ownership_service.py), and the dependencies here give the endpoint what it decided: an `OwnedProject` or
`OwnedVersion` (app/core/ownership.py), which is what the repositories take. The Auth0 access token of a single sign-on
user is kept in their session, and `current_adr_access_token` gives it to the endpoints that call ADR.

A few endpoints are for the developers, not for the users of the app. They do not use the hint login at all. The caller
sends a GitHub token, and `github_team_member` lets them in only if the token's user is in a set GitHub team.
"""

from dataclasses import dataclass
from typing import Annotated

import structlog
from fastapi import Depends, Header
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import SecretStr

from app.clients.github_client import GitHub
from app.core import schemas
from app.core.config import SettingsDep
from app.core.errors import GitHubTokenRequiredError, LoginRequiredError, NotInGitHubTeamError
from app.core.ownership import GUEST_USER, OwnedProject, OwnedVersion, User
from app.core.session_cookie import CurrentWebSession
from app.services.ownership_service import OwnershipService, get_ownership_service

log = structlog.get_logger()


def current_user(session: CurrentWebSession) -> User:
    if session is None:
        return User(id=GUEST_USER)
    if session.is_guest:
        # A guest who was given versions has a session that lists them
        return User(id=GUEST_USER, guest_version_ids=session.guest_version_ids)
    return User(id=session.user_id)


def current_adr_access_token(session: CurrentWebSession) -> str | None:
    """The user's Auth0 access token, kept in the session of a single sign-on user so that ADR can be called as them. It
    is None for everyone else (a guest, a dev login). The session ends when the token expires
    (app/services/web_sessions_service.py), so a token here still works.

    The token is a credential. Use it only to call ADR, never put it in a response, a log line or an error message.
    """
    if session is None or session.is_guest:
        return None
    return session.access_token or None


def requested_version_id(x_version_id: Annotated[str | None, Header()] = None) -> str | None:
    """The version id in the X-Version-Id header, exactly as the browser sent it. It is not checked, so it may be missing,
    or be a version that does not exist or belongs to someone else.

    Only use this where such a version is not an error. `GET /project/current` does: it checks the version with
    `OwnershipService.find_owned_version` and answers with no project if it is not usable. An endpoint that works on a version should use `current_version_id`,
    which checks that the user may use it.
    """
    return x_version_id or None


Ownership = Annotated[OwnershipService, Depends(get_ownership_service)]


async def current_version_id(
    user: Annotated[User, Depends(current_user)],
    version_id: Annotated[str | None, Depends(requested_version_id)],
    ownership: Ownership,
) -> OwnedVersion:
    """The project version this request works on, after checking on every request that the user may use it (see
    `OwnershipService.current_version`): 403 INVALID_VERSION if not, or 401 for a guest whose login has ended."""
    return await ownership.current_version(user, version_id)


def logged_in_user(user: Annotated[User, Depends(current_user)]) -> User:
    """For endpoints that guests may not use (Kotlin: SecurePaths)."""
    if user.is_guest:
        raise LoginRequiredError
    return user


LoggedInUser = Annotated[User, Depends(logged_in_user)]


async def owned_project(project_id: int, user: LoggedInUser, ownership: Ownership) -> OwnedProject:
    """The project in the path, after checking that it is the user's (projectDoesNotExist if not).

    This runs before FastAPI checks the request body, so a project that is not the user's is an error even when the
    body is wrong too (Kotlin read the body first, see D14 in the porting checklist)."""
    return await ownership.owned_project(project_id, user)


async def owned_version(project_id: int, version_id: str, user: LoggedInUser, ownership: Ownership) -> OwnedVersion:
    """The version in the path, after checking that it is in the project in the path and that the project is the
    user's (versionDoesNotExist if not). As for `owned_project`, this comes before the body is checked."""
    return await ownership.owned_version(project_id, version_id, user)


async def owned_parent_version(
    project_id: int, body: schemas.NewVersionRequest, user: LoggedInUser, ownership: Ownership
) -> OwnedVersion:
    """The parent of a new version, which is in the request body, checked as `owned_version` checks a version.

    It takes the body, so FastAPI checks the body first, as Kotlin did. The endpoint takes the same `body` too (FastAPI
    parses the request once and gives it to both)."""
    return await ownership.owned_version(project_id, body.parent, user)


ProjectOfUser = Annotated[OwnedProject, Depends(owned_project)]
VersionOfUser = Annotated[OwnedVersion, Depends(owned_version)]
ParentVersionOfUser = Annotated[OwnedVersion, Depends(owned_parent_version)]


@dataclass(frozen=True)
class GitHubUser:
    """A member of the GitHub team that may use the developer endpoints."""

    login: str


# Reads "Authorization: Bearer <token>". Without auto_error, a missing header or another scheme gives None, so that this
# API answers with its own error. It also puts the scheme in the API docs.
_bearer = HTTPBearer(
    auto_error=False, description="A GitHub token of a member of the team in HINT_GITHUB_AUTH_TEAM_SLUG"
)


async def github_team_member(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    settings: SettingsDep,
    github: GitHub,
) -> GitHubUser:
    """The caller, if their GitHub token is the token of a member of the team in the settings.

    It does not look at the hint login: a logged in user without a token does not get in. The checks, in order:

    - No token: 401 `githubTokenRequired`.
    - No team in the settings: 403 `notInGitHubTeam`. Nobody gets in, and GitHub is not called.
    - GitHub does not accept the token: 401 `githubTokenInvalid`.
    - The user is not an active member of the team: 403 `notInGitHubTeam`.
    - GitHub does not answer as expected: 502 `githubFailed`.

    Each check calls GitHub twice (who the user is, then the team). Nothing is kept between requests.

    The token is a secret. It is only sent to GitHub. The log has the outcome and the GitHub login (a public user name),
    which says who downloaded what.
    """
    if credentials is None:
        raise GitHubTokenRequiredError()
    token = SecretStr(credentials.credentials)
    org, team = settings.github_auth_org, settings.github_auth_team_slug
    if not org or not team:
        log.warning("No GitHub team is set (HINT_GITHUB_AUTH_ORG, HINT_GITHUB_AUTH_TEAM_SLUG), so nobody gets in")
        raise NotInGitHubTeamError()
    login = await github.login(token)
    if not await github.is_team_member(token, org, team, login):
        log.warning("GitHub user is not in the team", github_login=login, org=org, team=team)
        raise NotInGitHubTeamError()
    log.info("GitHub user is in the team", github_login=login, org=org, team=team)
    return GitHubUser(login=login)


GitHubTeamMember = Annotated[GitHubUser, Depends(github_team_member)]
