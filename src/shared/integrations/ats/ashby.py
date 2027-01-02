"""Ashby job posting API: https://developers.ashbyhq.com/docs/public-job-posting-api"""

from datetime import datetime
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

PERIODS = {
    "1 YEAR": "year",
    "1 MONTH": "month",
    "1 WEEK": "week",
    "1 DAY": "day",
    "1 HOUR": "hour",
}


class Ashby:
    def fetch_jobs(self, board_token: str) -> list[Posting]:
        """Every posting listed on the board"""
        url = f"https://api.ashbyhq.com/posting-api/job-board/{quote(board_token, safe='')}"
        postings = get_json(url, {"includeCompensation": "true"})["jobs"]
        # Unlisted postings are only meant for people given the direct link.
        return [to_job(posting) for posting in postings if posting.get("isListed", True)]


def to_job(posting: dict[str, Any]) -> Posting:
    """Normalize one posting from the API"""
    department = posting.get("department")
    employment_type = posting.get("employmentType")
    workplace_type = posting.get("workplaceType")
    attributes = JobAttributes(
        department=TextAttribute(value=department, source="ats") if department else None,
        employment_type=TextAttribute(value=employment_type, source="ats")
        if employment_type
        else None,
        workplace_type=WorkplaceType(value=workplace_type.lower(), source="ats")
        if workplace_type
        else None,
        salary=parse_salary(posting.get("compensation") or {}),
    )
    published_at = posting.get("publishedAt")
    job = {
        "ats_job_id": posting["id"],
        "url": posting["jobUrl"],
        "title": posting["title"].strip(),
        "title_norm": normalize_title(posting["title"]),
        "locations": to_locations(posting),
        "attributes": attributes.model_dump(exclude_none=True),
        "description_text": html_to_text(posting.get("descriptionHtml") or ""),
        "ats_updated_at": datetime.fromisoformat(published_at) if published_at else None,
    }
    return Posting(**job, content_hash=content_hash(job))  # type: ignore[typeddict-item]


def to_locations(posting: dict[str, Any]) -> list[dict[str, Any]]:
    """The main and secondary locations"""
    # Not isRemote: Ashby sets that for hybrid jobs too.
    remote = {"remote": True} if posting.get("workplaceType") == "Remote" else {}
    locations = []
    for place in [posting, *(posting.get("secondaryLocations") or [])]:
        address = place.get("address") or {}
        # The docs show secondary addresses without the postalAddress level.
        address = address.get("postalAddress") or address
        locations += parse_address(
            place.get("location") or "",
            address.get("addressLocality"),
            address.get("addressRegion"),
            address.get("addressCountry"),
        )
    return [location | remote for location in locations]


def parse_salary(compensation: dict[str, Any]) -> Salary | None:
    """The posting's base salary range, if it publishes one"""
    for component in compensation.get("summaryComponents") or []:
        low, high = component.get("minValue"), component.get("maxValue")
        period = PERIODS.get(component.get("interval"))
        currency = component.get("currencyCode")
        if (
            component.get("compensationType") == "Salary"
            and period
            and currency
            and (low is not None or high is not None)
        ):
            return Salary(min=low, max=high, currency=currency, period=period, source="ats")
    return None
