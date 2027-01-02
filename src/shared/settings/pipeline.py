"""``config/pipeline.yaml``: the only config file in git and in the image."""

import os
from functools import cache
from pathlib import Path

from shared.schemas.base import StrictModel
from shared.utils.yaml_input import parse_yaml

DEFAULT_PATH = Path("config/pipeline.yaml")


class Inputs(StrictModel):
    companies_key: str = "inputs/companies.yaml"
    screening_key: str = "inputs/screening.yaml"
    profile_key: str = "inputs/profile.yml"


class PipelineConfig(StrictModel):
    inputs: Inputs = Inputs()


def load_pipeline_config(path: Path | None = None) -> PipelineConfig:
    """Read the config from ``path``, ``$PIPELINE_CONFIG`` or ``config/pipeline.yaml``."""
    path = path or Path(os.environ.get("PIPELINE_CONFIG", str(DEFAULT_PATH)))
    return parse_yaml(PipelineConfig, path.read_text())


@cache
def pipeline_config() -> PipelineConfig:
    """The process-wide config, read once per Lambda container."""
    return load_pipeline_config()
