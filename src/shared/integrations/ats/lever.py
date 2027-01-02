"""Lever postings API, global host only: https://github.com/lever/postings-api"""

import html
import re
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

from shared.integrations.ats.base import Posting
from shared.integrations.ats.http_client import get_json
from shared.integrations.ats.normalize import (
    content_hash,
    html_to_text,
    normalize_title,
    parse_address,
)
from shared.schemas.jobs import JobAttributes, Salary, TextAttribute, WorkplaceType

PAGE_SIZE = 100
# The docs say "on-site", the API returns "onsite". "unspecified" is left out.
WORKPLACE_TYPES = {"on-site": "onsite", "onsite": "onsite", "hybrid": "hybrid", "remote": "remote"}


class Lever:
    def fetch_jobs(self, board_token: str) -> list[Posting]:
        """Every published posting on the board"""
        url = f"https://api.lever.co/v0/postings/{quote(board_token, safe='')}"
        postings: list[dict[str, Any]] = []
        # Until an empty page: Lever documents no maximum page size, so a short page proves nothing.
        while page := get_json(
            url, {"mode": "json", "skip": str(len(postings)), "limit": str(PAGE_SIZE)}
        ):
            postings += page
        return [to_job(posting) for posting in postings]


def to_job(posting: dict[str, Any]) -> Posting:
    """Normalize one posting from the API"""
    categories = posting.get("categories") or {}
    department = categories.get("department")
    commitment = categories.get("commitment")
    workplace_type = WORKPLACE_TYPES.get(posting.get("workplaceType") or "")
    attributes = JobAttributes(
        department=TextAttribute(value=department, source="ats") if department else None,
        employment_type=TextAttribute(value=commitment, source="ats") if commitment else None,
        workplace_type=WorkplaceType(value=workplace_type, source="ats")
        if workplace_type
        else None,
        salary=parse_salary(posting.get("salaryRange") or {}),
    )
    description = [
        posting.get("description") or "",
        *(
            f"<h3>{html.escape(section['text'])}</h3><ul>{section['content']}</ul>"
            for section in posting.get("lists") or []
        ),
        posting.get("additional") or "",
        posting.get("salaryDescription") or "",
    ]
    created_at = posting.get("createdAt")
    job = {
        "ats_job_id": posting["id"],
        "url": posting["hostedUrl"],
        "title": posting["text"].strip(),
        "title_norm": normalize_title(posting["text"]),
        "locations": to_locations(posting),
        "attributes": attributes.model_dump(exclude_none=True),
        "description_text": html_to_text("<br>".join(description)),
        # Milliseconds. Lever publishes no updated time.
        "ats_updated_at": datetime.fromtimestamp(created_at / 1000, UTC) if created_at else None,
    }
    return Posting(**job, content_hash=content_hash(job))  # type: ignore[typeddict-item]


def to_locations(posting: dict[str, Any]) -> list[dict[str, Any]]:
    """The primary location, which the country belongs to, and the other ones"""
    categories = posting.get("categories") or {}
    primary = categories.get("location") or ""
    country = posting.get("country")
    remote = {"remote": True} if posting.get("workplaceType") == "remote" else {}
    # The country is already an ISO code, so it also covers those parse_address doesn't know.
    known = {"country": country} if country else {}
    locations = [known | place for place in parse_address(primary, None, None, country)]
    for text in categories.get("allLocations") or []:
        if text != primary:
            locations += parse_address(text, None, None, None)
    return [location | remote for location in locations]


def parse_salary(salary_range: dict[str, Any]) -> Salary | None:
    """The posting's salary range, if it publishes one"""
    low, high = salary_range.get("min"), salary_range.get("max")
    currency = salary_range.get("currency")
    # E.g. "per-year-salary" or "per-hour-wage"
    period = re.match(r"per-(year|month|week|day|hour)\b", salary_range.get("interval") or "")
    if not period or not currency or (low is None and high is None):
        return None
    return Salary(min=low, max=high, currency=currency, period=period[1], source="ats")
