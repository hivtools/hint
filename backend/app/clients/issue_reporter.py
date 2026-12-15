"""Where an error report goes: the support team's issue tracker.

This is Freshdesk, at `issue_report_url`, with the API key `freshdesk_api_key`. The router does not depend on that: it
calls `IssueReporter.send` and gives the browser the answer. To change where reports go, add a class with a `send`
method and return it from `get_issue_reporter`.
"""

import html
from http import HTTPStatus
from typing import Annotated, Any, Protocol

import httpx2
import structlog
from fastapi import Depends, Header, Request
from pydantic import SecretStr

from app.clients.responses import TIMEOUT_SECONDS
from app.core.config import SettingsDep
from app.core.messages import negotiate_language, t
from app.core.responses import HintResponse
from app.core.schemas import ErrorReport

log = structlog.get_logger()


def create_issue_report_http_client() -> httpx2.AsyncClient:
    # Does not connect yet. The first request does.
    return httpx2.AsyncClient(timeout=TIMEOUT_SECONDS)


class IssueReporter(Protocol):
    async def send(self, report: ErrorReport) -> HintResponse:
        """Sends the report. The answer is for the browser: a success if the report was taken, and a failure if not.
        The project is only copied to the support user after a success."""
        ...


DOWNLOAD_LABELS = {
    "Spectrum": "Spectrum ID",
    "CoarseOutput": "Coarse output ID",
    "Summary": "Summary ID",
    "Comparison": "Comparison ID",
    "Datapack": "Datapack ID",
}


# What Freshdesk takes for a new ticket (POST /api/v2/tickets)
TICKET_STATUS_OPEN = 2
TICKET_PRIORITY_MEDIUM = 2
SUBJECT_MAX_LENGTH = 255


class FreshdeskReporter:
    """Opens a ticket in Freshdesk for the report.

    The browser gets a success with no data when the ticket is made. A failure to connect is a failure with a message
    of this API. Any other answer of Freshdesk is an unexpected error: the key, the address or a field of the ticket is
    wrong, which is not for the user to act on. Its body is not sent to the browser, and only the names and codes of
    its errors are logged: Freshdesk's messages may repeat what the user typed.
    """

    def __init__(self, http: httpx2.AsyncClient, url: SecretStr, api_key: SecretStr, language: str):
        self._http = http
        self._url = url
        self._api_key = api_key
        self._language = language

    async def send(self, report: ErrorReport) -> HintResponse:
        base_url = self._url.get_secret_value().rstrip("/")
        api_key = self._api_key.get_secret_value()
        if not base_url or not api_key:
            # A deployment that has not set them. Not for the user to act on, so an unexpected error.
            msg = "HINT_ISSUE_REPORT_URL and HINT_FRESHDESK_API_KEY must be set to send an error report"
            raise RuntimeError(msg)
        try:
            # Freshdesk's basic auth: the API key is the user name, and the password is anything
            r = await self._http.post(f"{base_url}/api/v2/tickets", json=self._ticket(report), auth=(api_key, "X"))
        except httpx2.RequestError as e:
            log.error("No response from Freshdesk", error=type(e).__name__)  # noqa: TRY400
            return HintResponse.failure(500, t("noResponse", self._language))
        if r.status_code != HTTPStatus.CREATED:
            msg = f"Freshdesk did not create the ticket: status {r.status_code}, {_freshdesk_errors(r)}"
            raise RuntimeError(msg)
        log.info("Created a Freshdesk ticket", ticket=_ticket_id(r))
        return HintResponse.success(None, HTTPStatus.CREATED)

    def _ticket(self, report: ErrorReport) -> dict[str, Any]:
        """The ticket for the issue report. The requester is the email in the report: a guest types theirs in the form,
        and a logged-in user's is the one they logged in with. Freshdesk refuses a ticket whose email is not valid."""
        # Freshdesk refuses a subject longer than 255 characters. A long project name is cut: the description has it whole
        subject = f"{report.country} - {report.section}: {report.project_name}"[:SUBJECT_MAX_LENGTH]
        return {
            "name": report.name,
            "email": report.email,
            "subject": subject,
            "description": self._description_html(report),
            "status": TICKET_STATUS_OPEN,
            "priority": TICKET_PRIORITY_MEDIUM,
            # Sets "Naomi" as the option for the custom "Select application" ticket field.
            # Freshdesk automations route the ticket to the correct group using this selection.
            "custom_fields": {"cf_select_model": "Naomi"},
        }

    @staticmethod
    def _description_html(report: ErrorReport) -> str:
        """The Freshdesk API description field expects HTML to properly display"""

        def _html_text_line(description: str, text: object) -> str:
            # Both are escaped: the labels of the download IDs and versions are keys the browser sent.
            # Escaping keeps newlines (in the user's description, or an error's detail), which then become <br>
            value = html.escape(str(text)).replace("\n", "<br>")
            return f"<p><strong>{html.escape(description)}:</strong> {value}</p>"

        def _download_ids_html() -> str:
            return "".join(
                _html_text_line(DOWNLOAD_LABELS.get(key, f"{key} ID"), value)
                for key, value in report.download_ids.items()
            )

        def _version_ids_html() -> str:
            return "".join(_html_text_line(key, value) for key, value in report.versions.items())

        def _errors_html() -> str:
            items = []
            for err in report.errors:
                fields = [("Error", err.error), ("Detail", err.detail), ("Key", err.key)]
                # Each field may be missing or empty. An error with none of them tells support nothing.
                lines = "".join(_html_text_line(label, value) for label, value in fields if value)
                if lines:
                    items.append(f"<li>{lines}</li>")
            if not items:
                return _html_text_line("Errors", "none")
            return _html_text_line("Errors", len(items)) + f"<ul>{''.join(items)}</ul>"

        return (
            _html_text_line("User description", report.description)
            + _html_text_line("Name", report.name)
            + _html_text_line("Email", report.email)
            + _html_text_line("Country", report.country)
            + _html_text_line("Project ID", report.project_id)
            + _html_text_line("Project name", report.project_name)
            + _html_text_line("Section", report.section)
            + _html_text_line("Model run ID", report.model_run_id)
            + _html_text_line("Calibrate ID", report.calibrate_id)
            + _download_ids_html()
            + _version_ids_html()
            + _html_text_line("Browser", report.browser_agent)
            + _errors_html()
        )


def _freshdesk_errors(r: httpx2.Response) -> str:
    """The field and code of each error in a failure of Freshdesk, such as "email: invalid_value". Not its messages,
    which may repeat what the user typed."""
    try:
        errors = r.json().get("errors") or []
        return ", ".join(f"{e.get('field')}: {e.get('code')}" for e in errors) or "no errors listed"
    except ValueError, AttributeError:
        return "an answer that is not Freshdesk's JSON"


def _ticket_id(r: httpx2.Response) -> object:
    try:
        return r.json().get("id")
    except ValueError, AttributeError:
        return None


def get_issue_reporter(
    request: Request,
    settings: SettingsDep,
    accept_language: Annotated[str | None, Header()] = None,
) -> IssueReporter:
    return FreshdeskReporter(
        request.app.state.issue_report_http,
        settings.issue_report_url,
        settings.freshdesk_api_key,
        negotiate_language(accept_language),
    )


IssueReporting = Annotated[IssueReporter, Depends(get_issue_reporter)]
