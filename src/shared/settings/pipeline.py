"""``config/pipeline.yaml``: the only config file in git and in the image."""

import hashlib
import os
from functools import cache
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, model_validator

from shared.schemas.base import StrictModel
from shared.utils.yaml_input import parse_yaml

DEFAULT_PATH = Path("config/pipeline.yaml")


class Inputs(StrictModel):
    companies_key: str = "inputs/companies.yaml"
    screening_key: str = "inputs/screening.yaml"
    profile_key: str = "inputs/profile.yml"


class Prices(StrictModel):
    """USD per million tokens"""

    input: float
    cache_write: float
    cache_read: float
    output: float


class LlmConfig(StrictModel):
    model: str
    effort: Literal["low", "medium", "high", "xhigh", "max"]
    max_tokens: int = Field(gt=0)
    monthly_budget_usd: float = Field(ge=0)
    daily_cap: int = Field(ge=0)
    backlog_cap: int = Field(ge=0)
    backlog_window_days: int = Field(ge=0)
    reevaluation_window_days: int = Field(ge=0)
    max_attempts: int = Field(gt=0)
    prices: Prices


class Weights(StrictModel):
    role: float = Field(ge=0)
    skills: float = Field(ge=0)
    seniority: float = Field(ge=0)
    preference: float = Field(ge=0)

    @model_validator(mode="after")
    def _add_up_to_100(self) -> Self:
        if self.role + self.skills + self.seniority + self.preference != 100:
            raise ValueError("weights must add up to 100")
        return self


class Levels(StrictModel):
    """The share of a criterion's weight that each fit level earns"""

    strong: float = Field(ge=0, le=1)
    partial: float = Field(ge=0, le=1)
    weak: float = Field(ge=0, le=1)
    match: float = Field(ge=0, le=1)
    under: float = Field(ge=0, le=1)
    over: float = Field(ge=0, le=1)


class ScoringConfig(StrictModel):
    threshold: float = Field(ge=0, le=100)
    weights: Weights
    levels: Levels
    red_flag_penalty: float = Field(ge=0)
    red_flag_max_penalty: float = Field(ge=0)

    @property
    def version(self) -> str:
        """Hash of the config, so a change re-scores the stored verdicts"""
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()


class PipelineConfig(StrictModel):
    inputs: Inputs = Inputs()
    timezone: str
    llm: LlmConfig
    scoring: ScoringConfig


def load_pipeline_config(path: Path | None = None) -> PipelineConfig:
    """Read the config from ``path``, ``$PIPELINE_CONFIG`` or ``config/pipeline.yaml``."""
    path = path or Path(os.environ.get("PIPELINE_CONFIG", str(DEFAULT_PATH)))
    return parse_yaml(PipelineConfig, path.read_text())


@cache
def pipeline_config() -> PipelineConfig:
    """The process-wide config, read once per Lambda container."""
    return load_pipeline_config()
