"""What the clients of hintr, ADR and the error report flow have in common.

Each service answers in its own way. A client has two kinds of call:

- A pass-through: the service's answer is sent on to the browser as it is. The call returns that answer in the format of
  this API, a `HintResponse` (app/core/responses.py), whether it is a success or a failure. The endpoint returns it, so
  it is an answer like any other, and the request's database changes are kept.
- A call whose answer this API reads. It returns the data, and raises an error if the service failed:
  `ServiceFailedError` with the service's failure, or another error of app/core/errors.py.

The helpers here turn what a service sent into a `HintResponse`.
"""

import json
from http import HTTPStatus
from typing import Any

import httpx2
import structlog

from app.core.messages import t
from app.core.responses import HintResponse

log = structlog.get_logger()

# How long to wait, in seconds. It applies to the connection, and to each wait for the next part of an answer.
TIMEOUT_SECONDS = 120


def answer_from_service(answer: httpx2.Response, language: str) -> HintResponse:
    """The answer of a service (hintr, or the error report flow), in the format of every answer of this API.

    An answer that has a `status` field already has that format. It goes to the browser as it is. Any other answer is
    wrapped: it is a success if the service said so, and if not, it is a failure that has the answer as its message. An
    answer that is not JSON is a failure with the message "Could not parse response".

    The body must have been read. The log names the service by the host and path that were called.
    """
    status = hint_status(answer.status_code)
    is_json, parsed = parse_json(answer.content)
    called = {"host": answer.request.url.host, "path": answer.request.url.path, "status": answer.status_code}
    if not is_json:
        log.error("A service answered with something that is not JSON", **called, body=repr(answer.content[:200]))
        return HintResponse.failure(500, t("unparseableResponse", language))

    if isinstance(parsed, dict) and "status" in parsed:
        return HintResponse(status, answer.content)
    if status < HTTPStatus.BAD_REQUEST:
        return HintResponse.success(parsed, status)
    # A string is the message as it is. Any other JSON becomes text.
    message = parsed if isinstance(parsed, str) else json.dumps(parsed)
    log.error("A service failed", **called, message=message)
    return HintResponse.failure(status, message)


def hint_status(service_status: int) -> int:
    """The status to send to the browser for the status of a service.

    A status up to 404 stays as it is. Any other status becomes 500. So does a number that is not a status.
    """
    try:
        HTTPStatus(service_status)
    except ValueError:
        return 500
    return service_status if service_status <= HTTPStatus.NOT_FOUND else 500


def parse_json(body: bytes) -> tuple[bool, Any]:
    """`(True, value)` if the body is JSON, and `(False, None)` if it is not."""
    try:
        return True, json.loads(body.decode("utf-8"))
    except ValueError:  # This includes a body that is not UTF-8.
        return False, None
