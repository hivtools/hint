import pytest
from cryptography.fernet import Fernet
from pydantic import ValidationError

from app.core.config import REQUIRED_IN_PRODUCTION, Settings


def test_defaults_match_the_development_database():
    url = Settings().database_url
    assert url.render_as_string(hide_password=False) == "postgresql+asyncpg://hintuser:changeme@localhost:5432/hint"


def test_reads_hint_prefixed_environment_variables(monkeypatch):
    monkeypatch.setenv("HINT_DB_HOST", "db")
    monkeypatch.setenv("HINT_DB_PASSWORD", "p@ss/word")
    url = Settings().database_url
    assert url.host == "db"
    assert url.password == "p@ss/word"
    # Special characters are escaped in the rendered URL
    assert "p%40ss%2Fword" in url.render_as_string(hide_password=False)


def test_password_is_not_shown_in_the_settings_repr():
    assert "changeme" not in repr(Settings())


def test_hintr_url_defaults_to_a_local_hintr_and_can_be_set(monkeypatch):
    assert Settings().hintr_url == "http://localhost:8888"
    monkeypatch.setenv("HINT_HINTR_URL", "http://hintr:8888")
    assert Settings().hintr_url == "http://hintr:8888"


def test_results_dir_defaults_to_the_folder_hintr_writes_to_and_can_be_set(monkeypatch):
    assert Settings().results_dir == "results"
    monkeypatch.setenv("HINT_RESULTS_DIR", "/mnt/results")
    assert Settings().results_dir == "/mnt/results"


def test_the_adr_settings_have_defaults_and_can_be_set(monkeypatch):
    assert Settings().adr_url == "https://dev.adr.fjelltopp.org/"
    assert Settings().adr_api_key is None
    assert (Settings().adr_schema_this_year, Settings().adr_schema_last_year) == (
        "country-estimates-27",
        "country-estimates-26",
    )
    monkeypatch.setenv("HINT_ENVIRONMENT", "development")
    monkeypatch.setenv("HINT_ADR_URL", "https://adr.example/")
    monkeypatch.setenv("HINT_ADR_API_KEY", "a-key")
    monkeypatch.setenv("HINT_ADR_SCHEMA_THIS_YEAR", "country-estimates-28")
    key = Settings().adr_api_key
    assert key is not None
    assert key.get_secret_value() == "a-key"
    assert Settings().adr_url == "https://adr.example/"
    assert Settings().adr_schema_this_year == "country-estimates-28"


def test_the_key_for_adr_is_not_shown_in_the_settings_repr():
    assert "a-key-of-adr" not in repr(Settings(environment="development", adr_api_key="a-key-of-adr"))


def test_an_api_is_in_production_unless_it_is_set_to_development(monkeypatch):
    assert Settings().environment == "production"
    monkeypatch.setenv("HINT_ENVIRONMENT", "development")
    assert Settings().environment == "development"


def test_a_production_api_does_not_start_with_a_setting_for_development_only():
    with pytest.raises(ValidationError, match="only for development"):
        Settings(adr_api_key="a-key")
    with pytest.raises(ValidationError, match="only for development"):
        Settings(environment="production", adr_api_key="a-key")


def test_a_development_api_can_have_the_settings_for_development_only():
    assert Settings(environment="development", adr_api_key="a-key")


def test_no_github_team_is_set_by_default_so_nobody_gets_in(monkeypatch):
    assert (Settings().github_auth_org, Settings().github_auth_team_slug) == ("", "")
    assert Settings().github_api_url == "https://api.github.com"
    monkeypatch.setenv("HINT_GITHUB_AUTH_ORG", "hivtools")
    monkeypatch.setenv("HINT_GITHUB_AUTH_TEAM_SLUG", "naomi-debug")
    monkeypatch.setenv("HINT_GITHUB_API_URL", "https://github.example")
    assert (Settings().github_auth_org, Settings().github_auth_team_slug) == ("hivtools", "naomi-debug")
    assert Settings().github_api_url == "https://github.example"


def test_a_production_api_does_not_start_with_dev_users():
    """A dev user logs in with no password, so a real deployment must refuse to start with one."""
    with pytest.raises(ValidationError, match="HINT_DEV_USERS is only for development"):
        Settings(dev_users="test.user@example.com")
    with pytest.raises(ValidationError, match="HINT_DEV_USERS is only for development"):
        Settings(environment="production", dev_users="test.user@example.com")


@pytest.mark.parametrize(
    "setting",
    [{"auth0_domain": "naomi.eu.auth0.com"}, {"application_url": "https://naomi.example"}],
    ids=["auth0", "https"],
)
def test_dev_users_are_refused_even_in_development_with_auth0_or_an_https_address(setting):
    """Either one means the API is reachable by real users, so a login with no password must not be there too."""
    with pytest.raises(ValidationError, match="HINT_DEV_USERS cannot be used with Auth0"):
        Settings(environment="development", dev_users="test.user@example.com", **setting)


def test_a_development_api_on_http_can_have_dev_users():
    settings = Settings(environment="development", dev_users="a@example.com, b@example.com")
    assert settings.dev_users == ["a@example.com", "b@example.com"]


def test_an_api_with_auth0_does_not_start_without_a_key_to_encrypt_the_tokens(monkeypatch):
    # tests/conftest.py sets a key for every test
    monkeypatch.delenv("HINT_SESSION_ENCRYPTION_KEYS")
    with pytest.raises(ValidationError, match="HINT_SESSION_ENCRYPTION_KEYS must be set with Auth0"):
        Settings(auth0_domain="naomi.eu.auth0.com", auth0_client_id="a-client")
    key = Fernet.generate_key().decode()
    assert Settings(auth0_domain="naomi.eu.auth0.com", auth0_client_id="a-client", session_encryption_keys=key)


def test_an_api_without_auth0_starts_without_a_key_to_encrypt_the_tokens(monkeypatch):
    monkeypatch.delenv("HINT_SESSION_ENCRYPTION_KEYS")
    assert Settings().session_encryption_keys == []


def test_an_api_does_not_start_with_a_key_that_is_not_a_fernet_key():
    """It fails at the start, not at the first login."""
    with pytest.raises(ValidationError, match="Fernet key"):
        Settings(session_encryption_keys=f"{Fernet.generate_key().decode()},not-a-key")


@pytest.fixture
def deployment(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """Every setting of a deployment, set in the environment as a deployment sets them."""
    for name in REQUIRED_IN_PRODUCTION:
        monkeypatch.setenv(f"HINT_{name.upper()}", "https://example.org" if name.endswith("url") else "value")
    return monkeypatch


def test_a_production_api_needs_every_setting_of_a_deployment():
    """The defaults are for development: they would send a deployment's users to the dev ADR, with no login."""
    assert Settings().missing_for_production() == [f"HINT_{name.upper()}" for name in REQUIRED_IN_PRODUCTION]


def test_a_production_api_with_every_setting_of_a_deployment_is_missing_none(deployment):
    assert Settings().missing_for_production() == []


def test_a_setting_of_a_deployment_that_is_given_the_value_of_its_default_counts_as_set(deployment):
    deployment.setenv("HINT_ADR_URL", "https://dev.adr.fjelltopp.org/")
    deployment.setenv("HINT_AUTH0_AUDIENCE", "naomi")
    assert Settings().missing_for_production() == []


def test_a_setting_of_a_deployment_that_is_empty_is_missing(deployment):
    deployment.setenv("HINT_AUTH0_DOMAIN", "")
    deployment.setenv("HINT_AUTH0_CLIENT_SECRET", "")
    assert Settings().missing_for_production() == ["HINT_AUTH0_DOMAIN", "HINT_AUTH0_CLIENT_SECRET"]


def test_a_development_api_needs_none_of_the_settings_of_a_deployment():
    assert Settings(environment="development").missing_for_production() == []


def test_the_build_commit_is_read_from_the_environment_and_blank_is_unknown(monkeypatch):
    assert Settings().build_commit is None
    monkeypatch.setenv("HINT_BUILD_COMMIT", "5a18156dd282867d486584f1c4300e378d66e808")
    assert Settings().build_commit == "5a18156dd282867d486584f1c4300e378d66e808"
    # The image sets it to "" when it was built without the build arg
    monkeypatch.setenv("HINT_BUILD_COMMIT", "")
    assert Settings().build_commit is None
