"""Operator commands. Run from the repo root: ``uv run python scripts/cli.py --help``."""

from pathlib import Path
from typing import Literal

import typer
from pydantic import BaseModel

from edit_s3_yaml import edit_s3_yaml
from shared.schemas.companies import CompanyList
from shared.schemas.profile import Profile
from shared.schemas.screening import ScreeningRules
from shared.settings.pipeline import pipeline_config

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"

# name -> (S3 key, model, example to start from)
INPUTS: dict[str, tuple[str, type[BaseModel], Path]] = {
    "companies": (
        pipeline_config().inputs.companies_key,
        CompanyList,
        EXAMPLES / "companies.example.yaml",
    ),
    "screening": (
        pipeline_config().inputs.screening_key,
        ScreeningRules,
        EXAMPLES / "screening.example.yml",
    ),
    "profile": (
        pipeline_config().inputs.profile_key,
        Profile,
        EXAMPLES / "profile.example.yml",
    ),
}

app = typer.Typer(no_args_is_help=True, help="Operator commands for the job discovery pipeline.")


@app.callback()
def main() -> None:
    """Keeps `edit` a subcommand while it is the only one."""


@app.command()
def edit(name: Literal["companies", "screening", "profile"]) -> None:
    """Edit an input in S3, uploading only if valid."""
    edit_s3_yaml(*INPUTS[name])


if __name__ == "__main__":
    app()
