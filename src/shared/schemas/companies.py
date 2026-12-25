"""``companies.yaml``: the tracked companies, kept only in the private S3 bucket."""

import re
from typing import Annotated, Literal

from pydantic import StringConstraints, field_validator

from shared.schemas.base import StrictModel
from shared.schemas.screening import Phrase

# At least one letter or digit, so the slug is never empty.
CompanyName = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"[^\W_]")]


def company_slug(name: str) -> str:
    """The company's identity: its name without case, outer whitespace or punctuation"""
    return re.sub(r"[\W_]+", "-", name.casefold()).strip("-")


class CompanyEntry(StrictModel):
    name: CompanyName
    ats: Literal["greenhouse", "lever", "ashby"]
    board: Phrase
    enabled: bool = True

    @property
    def slug(self) -> str:
        return company_slug(self.name)


class CompanyList(StrictModel):
    companies: list[CompanyEntry]

    @field_validator("companies")
    @classmethod
    def _unique(cls, value: list[CompanyEntry]) -> list[CompanyEntry]:
        names: dict[str, int] = {}
        boards: dict[tuple[str, str], int] = {}
        for i, entry in enumerate(value):
            if (first := names.setdefault(entry.slug, i)) != i:
                raise ValueError(f"entries {first} and {i} have the same name")
            if (first := boards.setdefault((entry.ats, entry.board), i)) != i:
                raise ValueError(f"entries {first} and {i} have the same ats and board")
        return value
