"""Documents stored as JSONB on ``jobs``. A field is absent when unknown, never guessed."""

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


class JobAttributes(StrictModel):
    # shortcut: only what Greenhouse lists, add the other design.md §6 fields with their adapters
    department: TextAttribute | None = None
