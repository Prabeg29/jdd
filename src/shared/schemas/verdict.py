"""The judge's verdict: its JSON schema is sent with every request and validates every result.

Stored verdicts are parsed again when the scoring config changes, so extend these models only
in ways that old verdicts still satisfy.
"""

from typing import Literal

from pydantic import Field, field_validator

from shared.schemas.base import StrictModel
from shared.schemas.jobs import JobAttributes


class Constraint(StrictModel):
    status: Literal["met", "violated", "not_stated"]
    quote: str = Field(description="Verbatim from the posting; empty when not_stated")


class HardConstraints(StrictModel):
    location: Constraint
    work_rights: Constraint
    experience: Constraint
    salary: Constraint


class RoleFit(StrictModel):
    level: Literal["strong", "partial", "weak"]
    evidence: str


class SkillsFit(StrictModel):
    level: Literal["strong", "partial", "weak"]
    matched_must_haves: list[str]
    missing_must_haves: list[str]
    evidence: str


class SeniorityFit(StrictModel):
    level: Literal["match", "under", "over"]
    evidence: str


class PreferenceFit(StrictModel):
    level: Literal["strong", "partial", "weak"]
    evidence: str


class RedFlag(StrictModel):
    flag: Literal[
        "candidate_dealbreaker",
        "unpaid_or_commission_only",
        "unpaid_trial_work",
        "unpaid_overtime",
        "excessive_on_call",
        "several_roles_in_one",
        "vague_duties",
    ]
    quote: str


class Verdict(StrictModel):
    constraints: HardConstraints
    role: RoleFit
    skills: SkillsFit
    seniority: SeniorityFit
    preference: PreferenceFit
    red_flags: list[RedFlag]
    strengths: list[str] = Field(max_length=3)
    gaps: list[str] = Field(max_length=2)
    summary: str = Field(description="One line")
    attributes: JobAttributes

    @field_validator("red_flags")
    @classmethod
    def _each_flag_once(cls, value: list[RedFlag]) -> list[RedFlag]:
        if len({item.flag for item in value}) != len(value):
            raise ValueError("duplicate red flag")
        return value
