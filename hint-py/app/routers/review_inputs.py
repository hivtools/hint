"""The charts and metadata of the review inputs page (Kotlin: ChartDataController and MetadataController).

hint says which files of the version each one is made from (app/services/version_hintr_service.py), and hintr reads
them from the uploads folder. None of these need a logged in user: guests review inputs too.
"""

from fastapi import APIRouter
from fastapi.responses import Response
from pydantic import BaseModel

from app.services.version_hintr_service import VersionHintr

router = APIRouter(tags=["hintr"])


@router.get("/chart-data/input-time-series/{series_type}")
async def input_time_series(series_type: str, hintr: VersionHintr) -> Response:
    return (await hintr.input_time_series(series_type)).response()


@router.get("/chart-data/input-comparison")
async def input_comparison(hintr: VersionHintr) -> Response:
    return (await hintr.input_comparison()).response()


@router.get("/chart-data/input-population")
async def input_population(hintr: VersionHintr) -> Response:
    return (await hintr.input_population()).response()


class ReviewInputsRequest(BaseModel):
    types: list[str]


@router.post("/meta/review-inputs/{iso3}")
async def review_inputs_metadata(iso3: str, body: ReviewInputsRequest, hintr: VersionHintr) -> Response:
    return (await hintr.review_input_metadata(iso3, body.types)).response()
