"""The format of every answer of this API: a status code, and the envelope `{"data", "errors", "status"}` that the Vue
app reads.

`HintResponse` is for what goes to the browser. The code that works out an answer returns its own data, and raises an
error (app/core/errors.py) if it fails. The one exception is an answer of hintr or ADR that is sent on as it is,
success or failure (a pass-through, see app/clients/responses.py).
"""

import json
from dataclasses import dataclass
from http import HTTPStatus
from typing import Any

from fastapi.responses import JSONResponse, Response

DEFAULT_ERROR = "OTHER_ERROR"


@dataclass(frozen=True)
class HintResponse:
    """An answer in the format of this API.

    The envelope is a dict, or the JSON text of one. Text is sent to the browser byte for byte, so an answer of hintr
    that is already in this format is not read and written again. It is read only when `data` is.
    """

    status_code: int
    body: dict[str, Any] | bytes

    @classmethod
    def success(cls, data: object, status_code: int = 200) -> HintResponse:
        return cls(status_code, {"data": data, "errors": [], "status": "success"})

    @classmethod
    def success_from_json(cls, data: bytes) -> HintResponse:
        """A success whose data is already JSON text. The text is put inside the envelope as it is: parsing it and
        writing it out again costs a lot of time and memory when it is large."""
        return cls(200, b'{"data":' + data + b',"errors":[],"status":"success"}')

    @classmethod
    def failure(cls, status_code: int, detail: str, code: str = DEFAULT_ERROR) -> HintResponse:
        """A failure with one error. Every failure of this API has this format."""
        return cls(status_code, {"data": {}, "errors": [{"error": code, "detail": detail}], "status": "failure"})

    @property
    def ok(self) -> bool:
        return self.status_code < HTTPStatus.BAD_REQUEST

    @property
    def envelope(self) -> dict[str, Any]:
        return json.loads(self.body) if isinstance(self.body, bytes) else self.body

    @property
    def data(self) -> Any:
        """The data of the envelope. A failure has `{}`, so check `ok` first."""
        return self.envelope["data"]

    def response(self) -> Response:
        if isinstance(self.body, bytes):
            return Response(content=self.body, status_code=self.status_code, media_type="application/json")
        # FastAPI sends this JSON as it is. It does not check or convert it again. This matters for a long list of
        # datasets.
        return JSONResponse(status_code=self.status_code, content=self.body)
