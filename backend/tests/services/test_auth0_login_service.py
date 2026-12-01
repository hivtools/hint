"""The steps of a login with Auth0 (app/services/auth0_login_service.py), with the fake Auth0 of tests/auth0.py. What
the browser sees of them is in tests/api/test_login.py."""

from collections.abc import AsyncIterator
from urllib.parse import parse_qs, urlparse

import pytest
import pytest_asyncio

from app.clients.auth0_client import Auth0Client
from app.core.config import Settings
from app.core.errors import InvalidEmailError, LoginCodeMissingError, LoginStateMismatchError, LoginStateMissingError
from app.services.auth0_login_service import Auth0LoginService, StartedLogin
from tests.auth0 import APPLICATION_URL, CLIENT_ID, CLIENT_SECRET, CODE, DOMAIN, TOKEN, FakeAuth0


@pytest_asyncio.fixture
async def auth0() -> AsyncIterator[FakeAuth0]:
    fake = FakeAuth0()
    yield fake
    await fake.http.aclose()


@pytest.fixture
def service(auth0: FakeAuth0) -> Auth0LoginService:
    settings = Settings(
        auth0_domain=DOMAIN,
        auth0_client_id=CLIENT_ID,
        auth0_client_secret=CLIENT_SECRET,
        application_url=APPLICATION_URL,
    )
    return Auth0LoginService(Auth0Client(auth0.http, settings), settings)


def test_start_gives_auth0_the_state_that_the_login_remembers(service):
    url, started = service.start(sign_up=False)

    assert parse_qs(urlparse(url).query)["state"] == [started.state]
    assert service.check_state(started.remembered, started.state) == started


def test_no_state_is_refused(service):
    _, started = service.start(sign_up=False)

    with pytest.raises(LoginStateMissingError):
        service.check_state(started.remembered, None)


@pytest.mark.parametrize("remembered", [None, "", "no-verifier", "other.verifier"])
def test_a_state_that_is_not_the_remembered_one_is_refused(service, remembered):
    with pytest.raises(LoginStateMismatchError):
        service.check_state(remembered, "the-state")


def test_a_state_that_is_not_ascii_is_the_wrong_state(service):
    with pytest.raises(LoginStateMismatchError):
        service.check_state("the-state.verifier", "é")


async def test_finish_gives_the_email_and_the_token(service, auth0):
    login = await service.finish(StartedLogin(state="s", code_verifier="v"), CODE)

    assert login.email == auth0.email
    assert login.token.access_token == TOKEN
    token_call = auth0.calls[0]
    assert parse_qs(token_call.content.decode())["code_verifier"] == ["v"]


async def test_finish_without_a_code_is_refused_and_auth0_is_not_called(service, auth0):
    with pytest.raises(LoginCodeMissingError):
        await service.finish(StartedLogin(state="s", code_verifier="v"), None)
    assert auth0.calls == []


async def test_finish_without_an_email_is_refused(service, auth0):
    auth0.email = None

    with pytest.raises(InvalidEmailError):
        await service.finish(StartedLogin(state="s", code_verifier="v"), CODE)
