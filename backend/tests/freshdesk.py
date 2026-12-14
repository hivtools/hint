"""A fake Freshdesk, the helpdesk that error reports are sent to (`issue_report_url`, `freshdesk_api_key`).

It is an HTTP transport, so no call goes over the network. It records each call and answers as Freshdesk does when it
makes a ticket (201, with the ticket as JSON), unless a test gives it another answer or makes the connection fail.
"""

import base64
import json
from dataclasses import dataclass, field
from typing import Any

import httpx2

from tests.support import FRESHDESK_API_KEY

FRESHDESK_URL = "https://helpdesk.example.freshdesk.com"
TICKETS_URL = f"{FRESHDESK_URL}/api/v2/tickets"
TICKET_ID = 42


def created() -> httpx2.Response:
    """Freshdesk's answer when it has made the ticket. Only part of the ticket: the reporter only reads its id."""
    return httpx2.Response(201, json={"id": TICKET_ID, "status": 2, "priority": 2})


def refused(*errors: tuple[str, str], status: int = 400) -> httpx2.Response:
    """Freshdesk's answer when it does not make the ticket: a field and a code for each error, and a message that may
    repeat what was sent."""
    return httpx2.Response(
        status,
        json={
            "description": "Validation failed",
            "errors": [{"field": f, "code": c, "message": f"the message about {f}"} for f, c in errors],
        },
    )


@dataclass
class FakeFreshdesk:
    calls: list[httpx2.Request] = field(default_factory=list)
    answer: httpx2.Response | Exception = field(default_factory=created)
    http: httpx2.AsyncClient = field(init=False)

    def __post_init__(self):
        self.http = httpx2.AsyncClient(transport=httpx2.MockTransport(self._handler))

    def tickets(self) -> list[Any]:
        """The body of each call, read as JSON."""
        return [json.loads(call.content) for call in self.calls]

    def _handler(self, request: httpx2.Request) -> httpx2.Response:
        self.calls.append(request)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def basic_auth(api_key: str = FRESHDESK_API_KEY) -> str:
    """The Authorization header that Freshdesk takes: the API key as the user name, and any password."""
    return "Basic " + base64.b64encode(f"{api_key}:X".encode()).decode()
