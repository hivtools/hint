"""Fitting and calibrating the model (Kotlin: ModelRunController and CalibrateController).

Running and validating a fit are made from the version's uploaded files, and which files is in
app/services/version_hintr_service.py. The calls that only ask after a task are in app/routers/hintr_forwards.py. None
of these need a logged in user: guests run models too. The debug zip is the exception: it is for developers, who show a
GitHub token instead of a hint login.
"""

from fastapi import APIRouter
from fastapi.responses import Response

from app.clients.hintr_client import Hintr
from app.core.dependencies import GitHubTeamMember
from app.core.schemas import ModelOptions
from app.services.version_hintr_service import VersionHintr

router = APIRouter(tags=["hintr"])


@router.get("/model/options")
async def model_options(hintr: VersionHintr) -> Response:
    return (await hintr.model_options()).response()


@router.post("/model/validate/options")
async def validate_model_options(body: ModelOptions, hintr: VersionHintr) -> Response:
    return (await hintr.validate_model_options(body)).response()


@router.post("/model/run")
async def run_model(body: ModelOptions, hintr: VersionHintr) -> Response:
    return (await hintr.run_model(body)).response()


@router.post("/calibrate/submit/{run_id}")
async def submit_calibration(run_id: str, body: ModelOptions, hintr: Hintr) -> Response:
    # No files and no version: the calibration is of a fit that hintr already has
    return (await hintr.submit_calibration(run_id, body)).response()


@router.get("/model/debug/{task_id}")
async def model_debug(task_id: str, member: GitHubTeamMember, hintr: Hintr) -> Response:
    """The debug zip of a model run, for a developer to run the model again on their own machine.

    It has the user's input files, so only a member of the GitHub team in the settings may download it. The R function
    `hintr::download_debug` calls this. hintr is called only after the GitHub check.
    """
    return await hintr.model_debug(task_id)
