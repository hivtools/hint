"""FreshdeskReporter (app/clients/issue_reporter.py): the ticket it sends, and what it makes of each answer of Freshdesk."""

import logging
from collections.abc import AsyncIterator

import httpx2
import pytest
import pytest_asyncio
from pydantic import SecretStr

from app.clients.issue_reporter import FreshdeskReporter
from app.core.schemas import ErrorReport, ErrorReportError
from tests.freshdesk import FRESHDESK_URL, TICKET_ID, TICKETS_URL, FakeFreshdesk, basic_auth, refused
from tests.support import FRESHDESK_API_KEY

REPORT = ErrorReport(
    name="Test User",
    email="someone@example.com",
    country="Malawi",
    project_id=1,
    project_name="p",
    section="Fit model",
    model_run_id="run1",
    calibrate_id="c1",
    download_ids={"Spectrum": "s1"},
    errors=[],
    description="d",
    browser_agent="b",
    versions={"hint": "v5"},
    time_stamp="2026-11-23T10:00:00.000Z",
)


@pytest_asyncio.fixture
async def freshdesk() -> AsyncIterator[FakeFreshdesk]:
    fake = FakeFreshdesk()
    yield fake
    await fake.http.aclose()


def reporter(
    freshdesk: FakeFreshdesk, language: str = "en", url: str = FRESHDESK_URL, api_key: str = FRESHDESK_API_KEY
) -> FreshdeskReporter:
    return FreshdeskReporter(freshdesk.http, SecretStr(url), SecretStr(api_key), language)


async def send(freshdesk: FakeFreshdesk, report: ErrorReport = REPORT) -> dict:
    """The ticket that Freshdesk got for the report."""
    await reporter(freshdesk).send(report)
    [ticket] = freshdesk.tickets()
    return ticket


async def test_a_ticket_is_posted_with_the_api_key_as_basic_auth(freshdesk):
    result = await reporter(freshdesk).send(REPORT)

    assert (result.status_code, result.data) == (201, None)
    [call] = freshdesk.calls
    assert call.method == "POST"
    assert str(call.url) == TICKETS_URL
    assert call.headers["authorization"] == basic_auth()
    assert call.headers["content-type"] == "application/json"


@pytest.mark.parametrize("url", [FRESHDESK_URL, f"{FRESHDESK_URL}/"], ids=["no slash", "trailing slash"])
async def test_the_address_may_end_with_a_slash(freshdesk, url):
    await reporter(freshdesk, url=url).send(REPORT)

    assert str(freshdesk.calls[0].url) == TICKETS_URL


async def test_the_ticket_is_from_the_reporter_and_open_for_the_naomi_group(freshdesk):
    ticket = await send(freshdesk)

    assert ticket["name"] == "Test User"
    assert ticket["email"] == "someone@example.com"
    assert ticket["subject"] == "Malawi - Fit model: p"
    assert (ticket["status"], ticket["priority"]) == (2, 2)
    assert ticket["custom_fields"] == {"cf_select_model": "Naomi"}
    assert set(ticket) == {"name", "email", "subject", "description", "status", "priority", "custom_fields"}


async def test_a_long_subject_is_cut_to_255_characters(freshdesk):
    report = REPORT.model_copy(update={"project_name": "p" * 300})

    ticket = await send(freshdesk, report)

    assert ticket["subject"] == ("Malawi - Fit model: " + "p" * 300)[:255]
    assert len(ticket["subject"]) == 255
    assert f"<p><strong>Project name:</strong> {'p' * 300}</p>" in ticket["description"]


async def test_the_description_has_every_field_of_the_report(freshdesk):
    report = REPORT.model_copy(
        update={
            "download_ids": {"Spectrum": "s1", "CoarseOutput": "c1", "Other": "o1"},
            "versions": {"hint": "v5", "naomi": "v1"},
        }
    )

    description = (await send(freshdesk, report))["description"]

    for line in [
        "<p><strong>User description:</strong> d</p>",
        "<p><strong>Name:</strong> Test User</p>",
        "<p><strong>Email:</strong> someone@example.com</p>",
        "<p><strong>Country:</strong> Malawi</p>",
        "<p><strong>Project ID:</strong> 1</p>",
        "<p><strong>Project name:</strong> p</p>",
        "<p><strong>Section:</strong> Fit model</p>",
        "<p><strong>Model run ID:</strong> run1</p>",
        "<p><strong>Calibrate ID:</strong> c1</p>",
        "<p><strong>Spectrum ID:</strong> s1</p>",
        "<p><strong>Coarse output ID:</strong> c1</p>",
        # A download the reporter has no label for is still shown
        "<p><strong>Other ID:</strong> o1</p>",
        "<p><strong>hint:</strong> v5</p>",
        "<p><strong>naomi:</strong> v1</p>",
        "<p><strong>Browser:</strong> b</p>",
        "<p><strong>Errors:</strong> none</p>",
    ]:
        assert line in description


async def test_what_the_user_typed_is_escaped_and_keeps_its_lines(freshdesk):
    report = REPORT.model_copy(
        update={"description": "<script>alert(1)</script>\nsecond line", "versions": {"<b>": "v & w"}}
    )

    description = (await send(freshdesk, report))["description"]

    assert "<script>" not in description
    assert "&lt;script&gt;alert(1)&lt;/script&gt;<br>second line" in description
    assert "<p><strong>&lt;b&gt;:</strong> v &amp; w</p>" in description


async def test_each_error_is_an_item_with_only_the_fields_it_has(freshdesk):
    report = REPORT.model_copy(
        update={
            "errors": [
                ErrorReportError(error="OTHER_ERROR", detail="It broke\non two lines", key="k1"),
                ErrorReportError(detail="only a detail"),
                # Nothing to tell support: not shown, and not counted
                ErrorReportError(error=None, detail=None, key=""),
            ]
        }
    )

    description = (await send(freshdesk, report))["description"]

    assert "<p><strong>Errors:</strong> 2</p><ul>" in description
    assert (
        "<li><p><strong>Error:</strong> OTHER_ERROR</p>"
        "<p><strong>Detail:</strong> It broke<br>on two lines</p>"
        "<p><strong>Key:</strong> k1</p></li>"
    ) in description
    assert "<li><p><strong>Detail:</strong> only a detail</p></li>" in description
    assert description.count("<li>") == 2


async def test_no_connection_is_a_failure_in_the_users_language(freshdesk, caplog):
    caplog.set_level(logging.INFO)
    freshdesk.answer = httpx2.ConnectError("refused")

    result = await reporter(freshdesk).send(REPORT)
    assert result.status_code == 500
    assert result.envelope["errors"] == [
        {"error": "OTHER_ERROR", "detail": "No response returned. The request may have timed out."}
    ]
    assert "No response from Freshdesk" in caplog.text

    result = await reporter(freshdesk, "fr").send(REPORT)
    assert result.envelope["errors"][0]["detail"] == "Aucune réponse reçue. La requête a peut-être expiré."


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        (
            refused(("email", "invalid_value"), ("subject", "missing_field")),
            "email: invalid_value, subject: missing_field",
        ),
        (refused(("cf_select_model", "invalid_value")), "cf_select_model: invalid_value"),
        (
            httpx2.Response(401, json={"code": "invalid_credentials", "message": "You have to be logged in"}),
            "no errors listed",
        ),
        (httpx2.Response(200, json={"id": 1}), "no errors listed"),
        (httpx2.Response(502, text="<h1>502 Bad Gateway</h1>"), "an answer that is not Freshdesk's JSON"),
        (httpx2.Response(500, json=["not", "an", "object"]), "an answer that is not Freshdesk's JSON"),
    ],
    ids=["invalid fields", "unknown option", "wrong key", "200 is not 201", "html", "json list"],
)
async def test_any_answer_but_created_is_an_unexpected_error(freshdesk, answer, expected):
    """It is the key, the address or a field of the ticket that is wrong: not for the user to act on."""
    freshdesk.answer = answer

    with pytest.raises(RuntimeError, match=f"status {answer.status_code}, {expected}$"):
        await reporter(freshdesk).send(REPORT)


async def test_freshdesks_messages_are_not_in_the_error(freshdesk):
    """They may repeat what the user typed."""
    freshdesk.answer = refused(("email", "invalid_value"))

    with pytest.raises(RuntimeError) as raised:
        await reporter(freshdesk).send(REPORT)

    assert "message" not in str(raised.value)


async def test_the_ticket_id_is_logged(freshdesk, caplog):
    caplog.set_level(logging.INFO)

    await reporter(freshdesk).send(REPORT)

    [record] = [r for r in caplog.records if r.getMessage() == "Created a Freshdesk ticket"]
    assert record.ticket == TICKET_ID


@pytest.mark.parametrize(("url", "api_key"), [("", FRESHDESK_API_KEY), (FRESHDESK_URL, ""), ("", "")])
async def test_no_address_or_key_is_an_error_and_sends_nothing(freshdesk, url, api_key):
    with pytest.raises(RuntimeError, match="HINT_ISSUE_REPORT_URL and HINT_FRESHDESK_API_KEY"):
        await reporter(freshdesk, url=url, api_key=api_key).send(REPORT)
    assert freshdesk.calls == []
