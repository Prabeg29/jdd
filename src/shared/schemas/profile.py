"""``profile.yml``: the candidate's resume and preferences, kept only in the private S3 bucket."""

from typing import Annotated

from pydantic import Field, StringConstraints

from shared.schemas.base import StrictModel
from shared.schemas.screening import Phrase

YearMonth = Annotated[str, StringConstraints(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")]


class Experience(StrictModel):
    company: Phrase
    title: Phrase
    start: YearMonth
    end: YearMonth | None = None  # None means current
    location: Phrase | None = None
    highlights: list[Phrase] = []


class Education(StrictModel):
    institution: Phrase
    degree: Phrase
    year: int | None = None


class Resume(StrictModel):
    """Deliberately has no contact fields: the judge doesn't need them."""

    summary: Phrase
    experience: list[Experience] = Field(min_length=1)
    skills: dict[Phrase, list[Phrase]] = Field(min_length=1)
    education: list[Education] = []
    certifications: list[Phrase] = []


class Preferences(StrictModel):
    target_roles: list[Phrase] = Field(min_length=1)
    must_have: list[Phrase] = []
    nice_to_have: list[Phrase] = []
    dealbreakers: list[Phrase] = []
    work_mode: Phrase | None = None
    company_stage: list[Phrase] = []
    notes: Phrase | None = None


class Profile(StrictModel):
    resume: Resume
    preferences: Preferences
