import logging

import httpx2
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import REQUIRED_IN_PRODUCTION, get_settings
from app.core.logging_setup import LogHandler
from app.main import app, lifespan


@pytest.fixture(autouse=True)
def development(monkeypatch):
    """A development API, which starts without the settings of a deployment. The settings are read again for each test."""
    monkeypatch.setenv("HINT_ENVIRONMENT", "development")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


async def test_a_production_api_does_not_start_without_the_settings_of_a_deployment(monkeypatch):
    monkeypatch.setenv("HINT_ENVIRONMENT", "production")
    get_settings.cache_clear()
    with pytest.raises(
        RuntimeError, match=r"not set: HINT_DB_HOST, HINT_DB_NAME, .*HINT_ISSUE_REPORT_URL, HINT_FRESHDESK_API_KEY"
    ):
        async with lifespan(app):
            pass


async def test_a_production_api_with_the_settings_of_a_deployment_starts(monkeypatch):
    monkeypatch.setenv("HINT_ENVIRONMENT", "production")
    for name in REQUIRED_IN_PRODUCTION:
        monkeypatch.setenv(f"HINT_{name.upper()}", "https://example.org" if name.endswith("url") else "value")
    get_settings.cache_clear()
    async with lifespan(app):
        assert isinstance(app.state.db_session_factory, async_sessionmaker)


async def test_lifespan_sets_up_the_session_factory():
    # The engine connects on first use, so this does not need a database
    async with lifespan(app):
        assert isinstance(app.state.db_session_factory, async_sessionmaker)


@pytest.mark.parametrize("client", ["hintr_http", "adr_http", "github_http"])
async def test_lifespan_sets_up_and_closes_the_http_clients(client):
    async with lifespan(app):
        http = getattr(app.state, client)
        assert isinstance(http, httpx2.AsyncClient)
        assert not http.is_closed
    assert http.is_closed


async def test_lifespan_sets_up_the_logging(monkeypatch):
    monkeypatch.setenv("HINT_LOG_LEVEL", "warning")
    get_settings.cache_clear()
    async with lifespan(app):
        root = logging.getLogger()
        assert any(isinstance(handler, LogHandler) for handler in root.handlers)
        assert root.level == logging.WARNING
