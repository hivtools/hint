"""Downloading the outputs of a model (Kotlin: DownloadController).

The status of a download is in app/routers/hintr_forwards.py. None of these need a logged in user: guests download too.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Body
from fastapi.responses import FileResponse, Response

from app.services.download_service import Downloads
from app.services.task_results import Results

router = APIRouter(tags=["hintr"])


@router.post("/download/submit/{download_type}/{task_id}")
async def submit_download(
    download_type: str,
    task_id: str,
    downloads: Downloads,
    body: Annotated[dict[str, Any] | None, Body()] = None,
) -> Response:
    """Queues a download of the outputs of a calibration. The body is what the browser sends (the state, notes and
    iso3). Only the types that the Vue app makes are accepted (see `app/services/download_service.py`). It does not use
    the version, so it needs no X-Version-Id header."""
    return (await downloads.submit(download_type, task_id, body)).response()


@router.get("/download/result/{task_id}")
async def download_result(task_id: str, results: Results) -> Response:
    """The file of a finished download. hintr is asked only where the file is, and it is sent from there in pieces:
    hintr's own call reads all of it into memory, and the files can be hundreds of megabytes."""
    download = await results.download_file(task_id)
    return FileResponse(download.path, media_type="application/octet-stream", filename=download.filename)
