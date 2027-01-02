"""Documents stored as JSONB on ``jobs``. A field is absent when unknown, never guessed."""

from datetime import datetime
from typing import Literal

from shared.schemas.base import StrictModel


class Location(StrictModel):
    """``text`` is what the ATS shows; the rest is filled only when recognized."""

    text: str
    city: str | None = None
    region: str | None = None
    country: str | None = None
    remote: bool | None = None


class TextAttribute(StrictModel):
    value: str
    source: Literal["ats", "llm"]


class WorkplaceType(StrictModel):
    value: Literal["onsite", "hybrid", "remote"]
    source: Literal["ats", "llm"]


class NumberAttribute(StrictModel):
    value: float
    source: Literal["ats", "llm"]


class TermsAttribute(StrictModel):
    value: list[str]
    source: Literal["ats", "llm"]


class Salary(StrictModel):
    min: float | None = None
    max: float | None = None
    currency: str
    period: Literal["year", "month", "week", "day", "hour"]
    source: Literal["ats", "llm"]


class JobAttributes(StrictModel):
    department: TextAttribute | None = None
    employment_type: TextAttribute | None = None
    workplace_type: WorkplaceType | None = None
    salary: Salary | None = None
    # No ATS supplies these two; the evaluation does.
    yoe_min: NumberAttribute | None = None
    work_rights: TermsAttribute | None = None


class RuleResult(StrictModel):
    rule: Literal["blocked_company", "title", "location", "salary", "work_rights", "experience"]
    outcome: Literal["pass", "fail", "unknown"]
    detail: str


class ScreeningResult(StrictModel):
    """The latest screening, replaced as a whole."""

    outcome: Literal["candidate", "screened_out"]
    rules: list[RuleResult]
    ruleset_version: str
    screened_at: datetime
