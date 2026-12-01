"""Downloading the outputs of a model (Kotlin: DownloadController).

The status of a download is in app/routers/hintr_forwards.py. None of these need a logged in user: guests download too.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Body
from fastapi.responses import FileResponse, Response

from app.clients.hintr_client import Hintr
from app.core.errors import UnknownDownloadTypeError
from app.services.task_results import Results

router = APIRouter(tags=["hintr"])

# The types of download that the Vue app makes. hintr also takes "coarse_output", its own name for "coarse-output", so
# that spelling is kept. hintr has other types (agyw) that nothing uses, and they are refused.
DOWNLOAD_TYPES = frozenset({"spectrum", "coarse-output", "coarse_output", "summary", "comparison", "datapack"})


@router.post("/download/submit/{download_type}/{task_id}")
async def submit_download(
    download_type: str,
    task_id: str,
    hintr: Hintr,
    body: Annotated[dict[str, Any] | None, Body()] = None,
) -> Response:
    """Queues a download of the outputs of a calibration. The body is what the browser sends (the state, notes and
    iso3), and it goes to hintr as it is, less any `vmmc`. The download is made from the calibration that hintr has, so it
    does not use the version: no X-Version-Id header is needed."""
    # Only the types that the Vue app makes, so hintr is not asked for one that nothing uses
    if download_type not in DOWNLOAD_TYPES:
        raise UnknownDownloadTypeError()
    # VMMC files are not used any more, and hintr would read the file at the path in it: the browser must not choose that
    payload = {key: value for key, value in (body or {}).items() if key != "vmmc"}
    return (await hintr.submit_download(download_type, task_id, payload)).response()


@router.get("/download/result/{task_id}")
async def download_result(task_id: str, results: Results) -> Response:
    """The file of a finished download. hintr is asked only where the file is, and it is sent from there in pieces:
    hintr's own call reads all of it into memory, and the files can be hundreds of megabytes."""
    download = await results.download_file(task_id)
    return FileResponse(download.path, media_type="application/octet-stream", filename=download.filename)
