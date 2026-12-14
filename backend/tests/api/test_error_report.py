"""POST /error-report (app/routers/error_report.py): the report is a ticket in Freshdesk, and the support user gets a copy
of the project.

The ticket, and what the reporter makes of each answer of Freshdesk, are in tests/clients/test_issue_reporter.py.
"""

import httpx2
import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.database import create_db_session_factory
from app.db.models import User
from tests.api.helpers import assert_failure, create_project, make_client
from tests.freshdesk import TICKETS_URL, basic_auth, refused
from tests.support import OTHER_USER, USER

SUPPORT_USER = OTHER_USER  # the default support_email


def report(email: str = USER, project_id: int | None = None, **fields) -> dict:
    """A report as the Vue app sends it (`ErrorReport.vue`)."""
    body = {
        "name": "Test User",
        "email": email,
        "country": "Malawi",
        "projectId": project_id,
        "projectName": "Malawi 2026",
        "section": "Fit model",
        "modelRunId": "run1",
        "calibrateId": "calibrate1",
        "downloadIds": {"spectrum": "spectrum1", "summary": "summary1", "coarse_output": "coarse1"},
        "errors": [{"detail": "Something went wrong", "error": "OTHER_ERROR", "key": "a-key"}],
        "description": "The fit stopped",
        "browserAgent": "Mozilla/5.0",
        "versions": {"naomi": "v1", "hintr": "v2", "rrq": "v3", "traduire": "v4", "hint": "v5"},
        "timeStamp": "2026-11-23T10:00:00.000Z",
    }
    return body | fields


async def projects_of(user: str) -> list[dict]:
    async with make_client(user) as client:
        r = await client.get("/projects/")
    assert r.status_code == 200
    return r.json()["data"]


async def test_the_report_is_sent_and_the_project_is_copied_to_the_support_user(api, freshdesk):
    project = await create_project(api, "Malawi 2026")
    await api.post(f"/project/{project['id']}/version", json={"parent": project["versions"][0]["id"]})

    r = await api.post("/error-report", json=report(project_id=project["id"]))

    assert r.status_code == 201
    assert r.json() == {"data": None, "errors": [], "status": "success"}
    [call] = freshdesk.calls
    assert str(call.url) == TICKETS_URL
    assert call.headers["authorization"] == basic_auth()
    [ticket] = freshdesk.tickets()
    assert (ticket["name"], ticket["email"]) == ("Test User", USER)
    assert ticket["subject"] == "Malawi - Fit model: Malawi 2026"
    assert f"<p><strong>Project ID:</strong> {project['id']}</p>" in ticket["description"]
    [copy] = await projects_of(SUPPORT_USER)
    assert copy["name"] == "Malawi 2026"
    assert copy["sharedBy"] == USER
    assert len(copy["versions"]) == 2
    # The reporter's project is as it was
    assert [p["id"] for p in await projects_of(USER)] == [project["id"]]


async def test_a_report_with_no_project_copies_nothing(api, freshdesk):
    r = await api.post("/error-report", json=report(project_id=None))

    assert r.status_code == 201
    assert len(freshdesk.calls) == 1
    assert await projects_of(SUPPORT_USER) == []


async def test_the_support_user_gets_no_copy_of_their_own_project(other_api, freshdesk):
    project = await create_project(other_api, "support's own")

    r = await other_api.post("/error-report", json=report(email=SUPPORT_USER, project_id=project["id"]))

    assert r.status_code == 201
    assert [p["id"] for p in await projects_of(SUPPORT_USER)] == [project["id"]]


async def test_whether_the_reporter_is_the_support_user_is_the_email_in_the_body(api, freshdesk):
    """The email is what the user typed. The project is still checked against who is logged in."""
    project = await create_project(api)

    r = await api.post("/error-report", json=report(email=SUPPORT_USER, project_id=project["id"]))
    assert r.status_code == 201
    assert await projects_of(SUPPORT_USER) == []

    r = await api.post("/error-report", json=report(email="someone.else@example.com", project_id=project["id"]))
    assert r.status_code == 201
    assert len(await projects_of(SUPPORT_USER)) == 1
    assert len(freshdesk.calls) == 2


async def test_a_guest_can_report_but_has_no_project_to_copy(api, freshdesk):
    async with make_client("guest") as guest:
        r = await guest.post("/error-report", json=report(email="guest"))
        assert r.status_code == 201

        r = await guest.post("/error-report", json=report(email="guest", project_id=5))

    # The report has gone before the project is looked at
    assert_failure(r, 400, "Project does not exist.")
    assert len(freshdesk.calls) == 2


@pytest.mark.parametrize("whose", ["someone else's", "unknown"])
async def test_a_project_that_is_not_the_reporters_is_not_copied(api, other_api, freshdesk, whose):
    project_id = (await create_project(other_api, "bees"))["id"] if whose == "someone else's" else 999

    r = await api.post("/error-report", json=report(project_id=project_id))

    assert_failure(r, 400, "Project does not exist.")
    assert len(freshdesk.calls) == 1
    assert [p["name"] for p in await projects_of(SUPPORT_USER)] == (["bees"] if whose == "someone else's" else [])


async def test_a_missing_support_user_is_an_error_after_the_report_has_gone(api, engine: AsyncEngine, freshdesk):
    project = await create_project(api)
    async with create_db_session_factory(engine)() as db_session, db_session.begin():
        await db_session.execute(delete(User).where(User.id == SUPPORT_USER))

    r = await api.post("/error-report", json=report(project_id=project["id"]))

    assert_failure(r, 400, "User does not exist.")
    assert len(freshdesk.calls) == 1


async def test_the_support_user_is_looked_up_before_the_project(api, engine: AsyncEngine, freshdesk):
    async with create_db_session_factory(engine)() as db_session, db_session.begin():
        await db_session.execute(delete(User).where(User.id == SUPPORT_USER))

    r = await api.post("/error-report", json=report(project_id=999))

    assert_failure(r, 400, "User does not exist.")


async def test_the_support_user_can_be_set(api, freshdesk, settings_overrides):
    settings_overrides["support_email"] = "guest"  # any user that exists
    project = await create_project(api)

    r = await api.post("/error-report", json=report(project_id=project["id"]))

    assert r.status_code == 201
    assert await projects_of(SUPPORT_USER) == []


@pytest.mark.parametrize(
    ("answer", "detail"),
    [
        (httpx2.ConnectError("refused"), "No response returned. The request may have timed out."),
        (refused(("email", "invalid_value")), "An unexpected error occurred"),
        (httpx2.Response(401, json={"code": "invalid_credentials"}), "An unexpected error occurred"),
        (httpx2.Response(502, text="<h1>502 Bad Gateway</h1>"), "An unexpected error occurred"),
    ],
    ids=["no connection", "invalid field", "wrong key", "502 html"],
)
async def test_no_copy_when_the_report_was_not_taken(api, freshdesk, answer, detail):
    freshdesk.answer = answer
    project = await create_project(api)

    r = await api.post("/error-report", json=report(project_id=project["id"]))

    assert r.status_code == 500
    assert r.json()["status"] == "failure"
    assert detail in r.json()["errors"][0]["detail"]
    assert await projects_of(SUPPORT_USER) == []


@pytest.mark.parametrize("missing", ["issue_report_url", "freshdesk_api_key"])
async def test_with_no_address_or_key_the_report_is_an_unexpected_error(api, freshdesk, settings_overrides, missing):
    settings_overrides[missing] = ""

    r = await api.post("/error-report", json=report())

    assert r.status_code == 500
    assert "An unexpected error occurred" in r.json()["errors"][0]["detail"]
    assert freshdesk.calls == []


async def test_the_ticket_has_the_reports_own_fields_only(api, freshdesk):
    body = report(somethingElse="dropped")
    body["errors"] = [{"detail": "only a detail"}, {"detail": None, "error": "E", "key": "k", "extra": "ignored"}]

    r = await api.post("/error-report", json=body)

    assert r.status_code == 201
    [ticket] = freshdesk.tickets()
    description = ticket["description"]
    assert "dropped" not in description
    assert "ignored" not in description
    assert "<p><strong>Errors:</strong> 2</p>" in description
    assert "<li><p><strong>Detail:</strong> only a detail</p></li>" in description
    assert "<li><p><strong>Error:</strong> E</p><p><strong>Key:</strong> k</p></li>" in description


@pytest.mark.parametrize(
    "body",
    [
        None,
        {},
        {"email": USER},
        {k: v for k, v in report().items() if k != "errors"},
        report(projectId="abc"),
    ],
    ids=["no body", "empty object", "most fields missing", "errors missing", "projectId not a number"],
)
async def test_bad_requests_send_nothing(api, freshdesk, body):
    r = await api.post("/error-report", json=body)

    assert r.status_code == 400
    assert freshdesk.calls == []


async def test_malformed_json_and_wrong_method(api, freshdesk):
    r = await api.post("/error-report", content=b"{no", headers={"Content-Type": "application/json"})
    assert r.status_code == 400

    r = await api.get("/error-report")
    assert r.status_code == 405
    assert freshdesk.calls == []
