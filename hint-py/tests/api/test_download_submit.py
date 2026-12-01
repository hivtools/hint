"""`POST /download/submit/{type}/{id}`: asking hintr to make a download of the outputs of a calibration
(app/routers/downloads.py and app/services/download_service.py).

A download does not use the version's files, so these tests use no version. What the client does with hintr's answer is
tested in tests/clients/test_hintr_client.py.
"""

import json
from typing import Any

import pytest

from tests.api.helpers import make_client
from tests.hintr import HINTR_FAILURE, SUCCESS, failure
from tests.support import OTHER_USER

PAYLOAD = {"iso3": "MWI", "state": {"step": 3}, "notes": {"project_notes": {"note": "x"}}}
APP_TYPES = ["spectrum", "coarse-output", "summary", "comparison", "datapack"]


def sent_to_hintr(hintr) -> list[tuple[str, str, Any]]:
    """(method, path, body) of each call, the body being None if there was none."""
    return [(c.method, c.url.path, json.loads(c.content) if c.content else None) for c in hintr.calls]


@pytest.mark.parametrize("download_type", [*APP_TYPES, "coarse_output"])
async def test_a_download_of_a_type_that_the_app_makes_is_sent_as_it_is(anonymous_client, hintr, download_type):
    r = await anonymous_client.post(f"/download/submit/{download_type}/c1", json=PAYLOAD)
    assert r.status_code == 200
    assert r.content == SUCCESS
    assert sent_to_hintr(hintr) == [("POST", f"/download/submit/{download_type}/c1", PAYLOAD)]


@pytest.mark.parametrize("download_type", ["agyw", "bogus", "Spectrum", "coarse output"])
async def test_any_other_type_is_refused_before_hintr_is_called(anonymous_client, hintr, download_type):
    r = await anonymous_client.post(f"/download/submit/{download_type}/c1", json=PAYLOAD)
    assert r.status_code == 400
    assert r.json() == failure("Unknown download type.")
    assert hintr.calls == []


@pytest.mark.parametrize(
    ("language", "detail"), [("fr", "Type de téléchargement inconnu."), ("pt", "Tipo de download desconhecido.")]
)
async def test_the_refusal_of_a_type_is_translated(anonymous_client, language, detail):
    r = await anonymous_client.post("/download/submit/agyw/c1", json=PAYLOAD, headers={"Accept-Language": language})
    assert r.json()["errors"][0]["detail"] == detail


@pytest.mark.parametrize("download_type", APP_TYPES)
async def test_a_vmmc_file_in_the_body_is_never_sent_to_hintr(anonymous_client, hintr, download_type):
    # hintr would read the file at that path, and the browser must not choose which file hintr reads
    await anonymous_client.post(
        f"/download/submit/{download_type}/c1", json={**PAYLOAD, "vmmc": {"path": "/etc/passwd"}}
    )
    assert sent_to_hintr(hintr) == [("POST", f"/download/submit/{download_type}/c1", PAYLOAD)]


async def test_a_download_needs_no_version_and_ignores_one_that_is_not_the_users(api, hintr, version_id):
    # Nothing of the version is read, so there is nothing to check
    async with make_client(OTHER_USER, version_id) as someone_else:
        r = await someone_else.post("/download/submit/spectrum/c1", json=PAYLOAD)
    assert r.status_code == 200
    assert sent_to_hintr(hintr) == [("POST", "/download/submit/spectrum/c1", PAYLOAD)]


async def test_a_failure_of_hintr_comes_back(anonymous_client, hintr):
    hintr.answer(400, json=HINTR_FAILURE)
    r = await anonymous_client.post("/download/submit/summary/c1", json=PAYLOAD)
    assert r.status_code == 400
    assert r.json() == HINTR_FAILURE


async def test_the_language_of_the_request_goes_to_hintr(anonymous_client, hintr):
    await anonymous_client.post("/download/submit/summary/c1", json=PAYLOAD, headers={"Accept-Language": "fr"})
    assert hintr.calls[0].headers["Accept-Language"] == "fr"


@pytest.mark.parametrize("body", [None, {}])
async def test_a_download_with_no_payload_is_sent_with_no_body(anonymous_client, hintr, body):
    await anonymous_client.post("/download/submit/summary/c1", json=body)
    assert sent_to_hintr(hintr) == [("POST", "/download/submit/summary/c1", None)]


async def test_a_download_with_a_payload_that_is_not_an_object_is_an_unexpected_error(anonymous_client, hintr):
    r = await anonymous_client.post("/download/submit/summary/c1", json=[1, 2])
    assert r.status_code == 400
    assert hintr.calls == []


async def test_the_id_of_a_download_cannot_change_the_path_of_the_call(anonymous_client, hintr):
    await anonymous_client.post("/download/submit/summary/c%23d%3Fe", json=PAYLOAD)
    assert hintr.calls[0].url.raw_path == b"/download/submit/summary/c%23d%3Fe"


async def test_the_api_docs_show_the_path_parameters(anonymous_client):
    docs = (await anonymous_client.get("/openapi.json")).json()["paths"]
    parameters = docs["/download/submit/{download_type}/{task_id}"]["post"]["parameters"]
    assert [(p["name"], p["in"]) for p in parameters if p["in"] == "path"] == [
        ("download_type", "path"),
        ("task_id", "path"),
    ]
