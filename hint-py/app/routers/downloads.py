"""Downloading the outputs of a model (Kotlin: DownloadController).

The status of a download is in app/routers/hintr_forwards.py. None of these need a logged in user: guests download too.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Body
from fastapi.responses import FileResponse, Response

from app.clients.hintr_client import Hintr
from app.core.schemas import FileType
from app.services.task_results import Results
from app.services.version_files import Files

router = APIRouter(tags=["hintr"])


@router.post("/download/submit/{download_type}/{task_id}")
async def submit_download(
    download_type: str,
    task_id: str,
    files: Files,
    hintr: Hintr,
    body: Annotated[dict[str, Any] | None, Body()] = None,
) -> Response:
    """The body is what the browser sends (the state, notes and iso3), to which hint adds the VMMC file for some types.

    The version is checked for every type, though only some use its files."""
    payload = dict(body or {})
    if download_type in ("spectrum", "datapack"):
        # Only ever the version's own file: one in the browser's body is dropped if the version has none
        vmmc = await files.get_file(FileType.VMMC)
        if vmmc is None:
            payload.pop("vmmc", None)
        else:
            payload["vmmc"] = vmmc
    return (await hintr.submit_download(download_type, task_id, payload)).response()


@router.get("/download/result/{task_id}")
async def download_result(task_id: str, results: Results) -> Response:
    """The file of a finished download. hintr is asked only where the file is, and it is sent from there in pieces:
    hintr's own call reads all of it into memory, and the files can be hundreds of megabytes."""
    download = await results.download_file(task_id)
    return FileResponse(download.path, media_type="application/octet-stream", filename=download.filename)
