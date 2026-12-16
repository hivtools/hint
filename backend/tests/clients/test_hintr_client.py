"""The hintr client: what it sends, and how what comes back (or does not) is turned into a hint response.

These apply to every call to hintr, whichever endpoint makes it.
"""

import json
from collections.abc import AsyncIterator

import httpx2
import pytest
from fastapi.responses import StreamingResponse
from pydantic import ValidationError

from app.clients.hintr_client import HintrClient
from app.core.errors import ServiceFailedError
from app.core.responses import HintResponse
from app.core.schemas import FileType, HintrFile, ModelOptions
from tests.hintr import HINTR_FAILURE, SUCCESS, FakeHintr, failure, success


@pytest.fixture
def client(hintr: FakeHintr) -> HintrClient:
    return HintrClient(hintr.http, "en")


async def test_the_call_is_made_with_the_method_and_path(client, hintr):
    await client.forward("POST", "/calibrate/options/MWI")
    assert [(c.method, c.url.path) for c in hintr.calls] == [("POST", "/calibrate/options/MWI")]


async def test_the_language_of_the_request_goes_to_hintr(hintr):
    await HintrClient(hintr.http, "fr-FR,fr;q=0.9").forward("GET", "/hintr/version")
    assert hintr.calls[0].headers["Accept-Language"] == "fr-FR,fr;q=0.9"


async def test_the_parameters_are_put_in_the_path(client, hintr):
    await client.forward("GET", "/model/status/{task_id}", {"task_id": "abc"})
    assert hintr.calls[0].url.path == "/model/status/abc"


async def test_a_parameter_cannot_change_the_path_or_add_a_query(client, hintr):
    await client.forward("GET", "/model/status/{task_id}", {"task_id": "a?b#c d/e"})
    assert hintr.calls[0].url.raw_path == b"/model/status/a%3Fb%23c%20d%2Fe"


async def test_hintrs_own_answer_comes_back_as_it_is(client):
    # The body is hintr's own, not read and written again
    assert await client.forward("GET", "/hintr/version") == HintResponse(200, SUCCESS)


@pytest.mark.parametrize("hintr_status", [400, 401, 403, 404])
async def test_error_statuses_up_to_404_are_passed_on(client, hintr, hintr_status):
    hintr.answer(hintr_status, json=HINTR_FAILURE)
    r = await client.forward("GET", "/hintr/version")
    assert (r.status_code, r.envelope) == (hintr_status, HINTR_FAILURE)


@pytest.mark.parametrize("hintr_status", [405, 409, 500, 503, 599])
async def test_other_error_statuses_become_500(client, hintr, hintr_status):
    hintr.answer(hintr_status, json=HINTR_FAILURE)
    r = await client.forward("GET", "/hintr/version")
    assert (r.status_code, r.envelope) == (500, HINTR_FAILURE)


async def test_an_unknown_status_becomes_500(client, hintr):
    hintr.answer(299, json=HINTR_FAILURE)
    assert (await client.forward("GET", "/hintr/version")).status_code == 500


async def test_a_failure_that_hintr_sends_with_a_200_is_passed_on(client, hintr):
    hintr.answer(200, json=HINTR_FAILURE)
    r = await client.forward("GET", "/hintr/version")
    assert (r.status_code, r.envelope) == (200, HINTR_FAILURE)


# hintr status, content, content type, and what hint answers (status and body)
HINTR_ODDITIES = {
    "plain text 503": (503, b"Service Unavailable", "text/plain", 500, failure("Could not parse response.")),
    "empty 500": (500, b"", "text/plain", 500, failure("Could not parse response.")),
    "200 but not json": (200, b"this is not json", "application/json", 500, failure("Could not parse response.")),
    "200 truncated json": (200, b'{"status": "succ', "application/json", 500, failure("Could not parse response.")),
    "200 not utf-8": (200, b'{"a": "\xff"}', "application/json", 500, failure("Could not parse response.")),
    "html 502": (
        502,
        b"<html><body><h1>502 Bad Gateway</h1></body></html>",
        "text/html",
        500,
        failure("Could not parse response."),
    ),
    "html 504": (
        504,
        b"<html><body><h1>504 Gateway Time-out</h1></body></html>",
        "text/html",
        500,
        failure("Could not parse response."),
    ),
    "200 json without status": (200, b'{"hello": "world"}', "application/json", 200, success({"hello": "world"})),
    "200 json string": (200, b'"just a string"', "application/json", 200, success("just a string")),
    "200 json list": (200, b"[1, 2, 3]", "application/json", 200, success([1, 2, 3])),
    "200 json null": (200, b"null", "application/json", 200, success(None)),
    "500 json object without status": (
        500,
        b'{"message": "oops"}',
        "application/json",
        500,
        failure('{"message": "oops"}'),
    ),
    "500 json string": (500, b'"a string error"', "application/json", 500, failure("a string error")),
    "500 json number": (500, b"42", "application/json", 500, failure("42")),
    "500 json true": (500, b"true", "application/json", 500, failure("true")),
    "500 json null": (500, b"null", "application/json", 500, failure("null")),
    "404 json list": (404, b"[1,  2]", "application/json", 404, failure("[1, 2]")),
}


@pytest.mark.parametrize(
    ("hintr_status", "content", "content_type", "hint_status", "body"),
    HINTR_ODDITIES.values(),
    ids=HINTR_ODDITIES.keys(),
)
async def test_what_hintr_sends_in_another_format_is_made_to_look_like_hintr(
    client, hintr, hintr_status, content, content_type, hint_status, body
):
    hintr.answer(hintr_status, content=content, headers={"Content-Type": content_type})
    assert await client.forward("GET", "/hintr/version") == HintResponse(hint_status, body)


@pytest.mark.parametrize(
    "error",
    [
        httpx2.ConnectError("refused"),
        httpx2.ReadTimeout("too slow"),
        httpx2.RemoteProtocolError("closed without a response"),
    ],
    ids=lambda e: type(e).__name__,
)
async def test_no_answer_from_hintr_is_a_500(client, hintr, error):
    hintr.fail_to_connect(error)
    r = await client.forward("GET", "/model/status/t1")
    assert r == HintResponse(500, failure("No response returned. The request may have timed out."))


# ---- The calls with a body: the shape of what hintr is sent. Which files each endpoint uses is tested with the endpoints.

FILE = HintrFile(path="uploads/h1", hash="h1", filename="a.csv", from_adr=False, resource_url=None)
FILE_JSON = {"path": "uploads/h1", "hash": "h1", "filename": "a.csv", "fromADR": False, "resource_url": None}
OPTIONS = ModelOptions(options={"a": 1}, version={"hintr": "1"}, iso3="MWI")


def sent(hintr: FakeHintr) -> tuple[str, str, object]:
    (call,) = hintr.calls
    return call.method, call.url.path, json.loads(call.content) if call.content else None


async def test_the_options_form_is_asked_for_with_the_files_as_the_body(client, hintr):
    await client.model_options({"shape": FILE})
    assert sent(hintr) == ("POST", "/model/options", {"shape": FILE_JSON})


async def test_the_options_are_validated_with_the_files_under_data(client, hintr):
    await client.validate_model_options(OPTIONS, {"shape": FILE})
    assert sent(hintr) == ("POST", "/validate/options", {"options": {"a": 1}, "data": {"shape": FILE_JSON}})


async def test_a_model_is_run_with_the_options_version_and_iso3_and_the_files_under_data(client, hintr):
    await client.run_model(OPTIONS, {"shape": FILE})
    assert sent(hintr) == (
        "POST",
        "/model/submit",
        {"options": {"a": 1}, "version": {"hintr": "1"}, "iso3": "MWI", "data": {"shape": FILE_JSON}},
    )


async def test_a_calibration_is_the_options_version_and_iso3(client, hintr):
    await client.submit_calibration("fit1", OPTIONS)
    assert sent(hintr) == (
        "POST",
        "/calibrate/submit/fit1",
        {"options": {"a": 1}, "version": {"hintr": "1"}, "iso3": "MWI"},
    )


async def test_a_time_series_has_the_files_under_data(client, hintr):
    await client.input_time_series(FileType.ANC, {"anc": FILE})
    assert sent(hintr) == ("POST", "/chart-data/input-time-series/anc", {"data": {"anc": FILE_JSON}})


@pytest.mark.parametrize(
    ("call", "path"), [("input_comparison", "input-comparison"), ("input_population", "input-population")]
)
async def test_the_comparison_and_population_charts_have_the_files_as_the_body(client, hintr, call, path):
    await getattr(client, call)({"shape": FILE})
    assert sent(hintr) == ("POST", f"/chart-data/{path}", {"shape": FILE_JSON})


async def test_the_review_input_metadata_has_the_files_under_data_with_null_for_a_missing_one(client, hintr):
    await client.review_input_metadata("MWI", {"anc": None, "shape": FILE})
    assert sent(hintr) == ("POST", "/review-input/metadata", {"data": {"anc": None, "shape": FILE_JSON}, "iso3": "MWI"})


async def test_a_download_is_sent_as_the_payload_and_without_a_payload_as_no_body(client, hintr):
    await client.submit_download("summary", "c1", {"iso3": "MWI", "pjnz": FILE})
    await client.submit_download("summary", "c1", {})
    assert [(c.url.path, c.content) for c in hintr.calls][1] == ("/download/submit/summary/c1", b"")
    assert json.loads(hintr.calls[0].content) == {"iso3": "MWI", "pjnz": FILE_JSON}


async def test_a_task_id_cannot_change_the_path_of_a_download_or_calibration(client, hintr):
    await client.submit_download("a?b", "c#d", {})
    await client.submit_calibration("e/f", OPTIONS)
    assert [c.url.raw_path for c in hintr.calls] == [b"/download/submit/a%3Fb/c%23d", b"/calibrate/submit/e%2Ff"]


async def test_the_path_of_the_results_of_a_calibration_is_the_one_hintr_gives(client, hintr):
    hintr.answer(200, json=success({"path": "t1/plot_data.duckdb"}))

    assert await client.calibrate_result_path("t1") == "t1/plot_data.duckdb"
    assert [(c.method, c.url.path, c.content) for c in hintr.calls] == [("GET", "/calibrate/result/path/t1", b"")]


@pytest.mark.parametrize(("exists", "expected"), [(True, True), (False, False), ("true", False), (None, False)])
async def test_whether_a_task_exists_is_what_hintr_says(client, hintr, exists, expected):
    hintr.answer(200, json=success({"exists": exists}))

    assert await client.task_exists("t1") is expected
    assert [(c.method, c.url.path, c.content) for c in hintr.calls] == [("GET", "/task/t1/exists", b"")]


@pytest.mark.parametrize("data", [None, [], "yes", {}])
async def test_an_answer_without_exists_means_that_the_task_does_not_exist(client, hintr, data):
    hintr.answer(200, json=success(data))

    assert await client.task_exists("t1") is False


@pytest.mark.parametrize("status", [400, 404, 500])
async def test_a_failure_of_hintr_is_raised_and_is_not_a_task_that_does_not_exist(client, hintr, status):
    hintr.answer(status, json=HINTR_FAILURE)

    with pytest.raises(ServiceFailedError) as raised:
        await client.task_exists("t1")

    assert raised.value.answer.status_code == (status if status <= 404 else 500)


async def test_no_answer_from_hintr_is_raised_when_asking_if_a_task_exists(client, hintr):
    hintr.fail_to_connect(httpx2.ConnectError("refused"))

    with pytest.raises(ServiceFailedError):
        await client.task_exists("t1")


async def test_a_task_id_cannot_change_the_path_when_asking_if_it_exists(client, hintr):
    await client.task_exists("a?b#c d/e")

    assert hintr.calls[0].url.raw_path == b"/task/a%3Fb%23c%20d%2Fe/exists"


async def test_where_a_download_is_comes_with_what_names_it(client, hintr):
    metadata = {"id": "t1", "areas": "MWI", "type": "spectrum", "file_label": "naomi-output", "file_extension": ".zip"}
    hintr.answer(200, json=success({"path": "t1/out.zip", "metadata": metadata}))

    result = await client.download_result("t1")

    assert result.path == "t1/out.zip"
    assert (result.metadata.areas, result.metadata.file_label, result.metadata.file_extension) == (
        "MWI",
        "naomi-output",
        ".zip",
    )
    assert [(c.method, c.url.path, c.content) for c in hintr.calls] == [("GET", "/download/result/path/t1", b"")]


async def test_what_is_not_a_download_to_hintr_is_not_one_here(client, hintr):
    hintr.answer(200, json=success({"path": "t1/out.zip"}))
    with pytest.raises(ValidationError):
        await client.download_result("t1")


@pytest.mark.parametrize("call", ["calibrate_result_path", "download_result"])
@pytest.mark.parametrize("status", [400, 404, 500])
async def test_a_failure_of_hintr_is_raised_with_hintrs_own_answer(client, hintr, call, status):
    hintr.answer(status, json=HINTR_FAILURE)

    with pytest.raises(ServiceFailedError) as raised:
        await getattr(client, call)("t1")

    assert (raised.value.answer.status_code, raised.value.answer.envelope) == (
        status if status <= 404 else 500,
        HINTR_FAILURE,
    )


@pytest.mark.parametrize("call", ["calibrate_result_path", "download_result"])
async def test_no_answer_from_hintr_is_raised_as_a_failure(client, hintr, call):
    hintr.fail_to_connect(httpx2.ConnectError("refused"))

    with pytest.raises(ServiceFailedError) as raised:
        await getattr(client, call)("t1")

    assert raised.value.answer == HintResponse(500, failure("No response returned. The request may have timed out."))


async def test_a_task_id_cannot_change_the_path_of_a_result(client, hintr):
    hintr.answer(
        200, json=success({"path": "p", "metadata": {"areas": "a", "file_label": "b", "file_extension": ".c"}})
    )
    await client.calibrate_result_path("a?b#c")
    await client.download_result("d/e")
    assert [c.url.raw_path for c in hintr.calls] == [
        b"/calibrate/result/path/a%3Fb%23c",
        b"/download/result/path/d%2Fe",
    ]


# ---- The debug zip of a model run: a file that goes on to the browser in pieces

ZIP_HEADERS = {
    "Content-Type": "application/octet-stream",
    "Content-Disposition": 'attachment; filename="t1_2026-11-19-10-00-00_naomi_debug.zip"',
}


async def pieces(*chunks: bytes, then: Exception | None = None) -> AsyncIterator[bytes]:
    """A body that arrives in pieces, and then stops with `then` if it is given.

    A real answer is always a stream. A fake answer made from bytes is read already, so it cannot be streamed again."""
    for chunk in chunks:
        yield chunk
    if then is not None:
        raise then


async def body(response: StreamingResponse) -> bytes:
    received = b""
    async for chunk in response.body_iterator:
        assert isinstance(chunk, bytes)
        received += chunk
    return received


async def test_the_debug_zip_is_sent_in_pieces_with_hintrs_headers(client, hintr):
    hintr.answer(200, content=pieces(b"PK\x03\x04", b"more of the zip"), headers=ZIP_HEADERS)

    response = await client.model_debug("t1")

    assert await body(response) == b"PK\x03\x04more of the zip"
    assert response.headers["content-type"] == "application/octet-stream"
    assert response.headers["content-disposition"] == ZIP_HEADERS["Content-Disposition"]
    [call] = hintr.calls
    assert (call.method, call.url.path) == ("GET", "/model/debug/t1")
    # Not compressed, so the bytes and the length go on as they are
    assert call.headers["Accept-Encoding"] == "identity"


async def test_the_length_of_the_zip_goes_on(client, hintr):
    hintr.answer(200, content=pieces(b"PK the zip"), headers={**ZIP_HEADERS, "Content-Length": "10"})
    response = await client.model_debug("t1")
    assert response.headers["content-length"] == "10"
    assert await body(response) == b"PK the zip"


async def test_a_zip_with_no_content_type_is_sent_as_bytes(client, hintr):
    hintr.answer(200, content=pieces(b"PK"))
    assert (await client.model_debug("t1")).headers["content-type"] == "application/octet-stream"


async def test_other_headers_of_hintr_do_not_go_on(client, hintr):
    hintr.answer(200, content=pieces(b"PK"), headers={**ZIP_HEADERS, "Set-Cookie": "a=b", "Server": "R"})
    response = await client.model_debug("t1")
    assert "set-cookie" not in response.headers
    assert "server" not in response.headers


async def test_a_task_id_cannot_change_the_path_of_the_debug_zip(client, hintr):
    hintr.answer(200, content=pieces(b"PK"))
    await client.model_debug("a?b/c")
    assert hintr.calls[0].url.raw_path == b"/model/debug/a%3Fb%2Fc"


async def test_the_answer_of_hintr_is_closed_when_the_zip_is_sent(client, hintr):
    answers = []
    hintr.respond = lambda request: answers.append(httpx2.Response(200, content=pieces(b"PK"))) or answers[-1]
    response = await client.model_debug("t1")
    await body(response)
    assert answers[0].is_closed


@pytest.mark.parametrize("status", [400, 404, 500])
async def test_a_failure_of_hintr_is_raised_with_hintrs_own_answer_for_the_debug_zip(client, hintr, status):
    invalid_task = {
        "status": "failure",
        "errors": [{"error": "INVALID_TASK", "detail": "Task 'x' does not exist"}],
        "data": None,
    }
    hintr.answer(status, json=invalid_task)

    with pytest.raises(ServiceFailedError) as raised:
        await client.model_debug("x")

    assert (raised.value.answer.status_code, raised.value.answer.envelope) == (status, invalid_task)


async def test_no_answer_from_hintr_is_raised_as_a_failure_for_the_debug_zip(client, hintr):
    hintr.fail_to_connect(httpx2.ConnectError("refused"))

    with pytest.raises(ServiceFailedError) as raised:
        await client.model_debug("t1")

    assert raised.value.answer == HintResponse(500, failure("No response returned. The request may have timed out."))


async def test_a_failure_whose_body_does_not_arrive_is_no_answer(client, hintr):
    hintr.answer(400, content=pieces(b'{"status": "fail', then=httpx2.ReadError("connection reset")))

    with pytest.raises(ServiceFailedError) as raised:
        await client.model_debug("t1")

    assert raised.value.answer == HintResponse(500, failure("No response returned. The request may have timed out."))


async def test_a_zip_that_stops_part_way_cuts_off_the_answer_and_is_logged(client, hintr, caplog):
    hintr.answer(200, content=pieces(b"PK", then=httpx2.ReadError("connection reset")), headers=ZIP_HEADERS)
    response = await client.model_debug("t1")

    with pytest.raises(httpx2.ReadError):
        await body(response)

    assert [r.path for r in caplog.records if r.getMessage() == "hintr stopped sending a file"] == ["/model/debug/t1"]
