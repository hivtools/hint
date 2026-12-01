"""Asking hintr to make a download of the outputs of a calibration.

A download is made from the calibration that hintr already has and what the browser sends (the state, notes and iso3),
so it does not use the version's files. The file itself is found by `app/services/task_results.py`.
"""

from collections.abc import Mapping
from typing import Annotated, Any

from fastapi import Depends

from app.clients.hintr_client import Hintr, HintrClient
from app.clients.responses import HintResponse
from app.core.errors import UnknownDownloadTypeError

# The types of download that the Vue app makes. hintr also knows "coarse_output", its own name for "coarse-output", so
# that spelling is kept. hintr has other types (agyw) that nothing uses, and they are refused.
DOWNLOAD_TYPES = frozenset({"spectrum", "coarse-output", "coarse_output", "summary", "comparison", "datapack"})


class DownloadService:
    def __init__(self, hintr: HintrClient):
        self._hintr = hintr

    async def submit(self, download_type: str, task_id: str, body: Mapping[str, Any] | None) -> HintResponse:
        """Queues a download and returns hintr's answer. A type that the Vue app does not make is refused before hintr
        is asked.

        A `vmmc` in the body is dropped. hintr would read the file at the path it names, and the browser must not
        choose which file hintr reads. VMMC files are not used any more, so hint never sends one."""
        if download_type not in DOWNLOAD_TYPES:
            raise UnknownDownloadTypeError()
        payload = {key: value for key, value in (body or {}).items() if key != "vmmc"}
        return await self._hintr.submit_download(download_type, task_id, payload)


def get_download_service(hintr: Hintr) -> DownloadService:
    return DownloadService(hintr)


Downloads = Annotated[DownloadService, Depends(get_download_service)]
