"""Greenhouse job board API: https://developers.greenhouse.io/job-board.html"""

import html
from datetime import datetime
from typing import Any
from urllib.parse import quote

from shared.integrations.ats.base import Posting
from shared.integrations.ats.http_client import get_json
from shared.integrations.ats.normalize import (
    content_hash,
    html_to_text,
    normalize_title,
    parse_locations,
)
from shared.schemas.jobs import JobAttributes, Salary, TextAttribute

# shortcut: Greenhouse states no pay period, so a range is taken as annual unless it tops out
# below this. Read the range's title if boards turn up with monthly pay above it.
MIN_ANNUAL_PAY = 10_000


class Greenhouse:
    def fetch_jobs(self, board_token: str) -> list[Posting]:
        """Every published posting on the board"""
        url = f"https://boards-api.greenhouse.io/v1/boards/{quote(board_token, safe='')}/jobs"
        return [to_job(posting) for posting in get_json(url, {"content": "true"})["jobs"]]

    def fetch_pay(self, board_token: str, ats_job_id: str) -> Salary | None:
        """One posting's pay, which the list endpoint leaves out"""
        board = quote(board_token, safe="")
        url = f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs/{ats_job_id}"
        posting = get_json(url, {"pay_transparency": "true"})
        return parse_pay(posting.get("pay_input_ranges") or [])


def to_job(posting: dict[str, Any]) -> Posting:
    """Normalize one posting from the API"""
    # Greenhouse's placeholder for a posting without a department.
    departments = {d["name"] for d in posting.get("departments") or []} - {"No Department"}
    attributes = JobAttributes(
        department=TextAttribute(value=", ".join(sorted(departments)), source="ats")
        if departments
        else None,
    )
    updated_at = posting.get("updated_at")
    job = {
        "ats_job_id": str(posting["id"]),
        "url": posting["absolute_url"],
        "title": posting["title"].strip(),
        "title_norm": normalize_title(posting["title"]),
        "locations": parse_locations((posting.get("location") or {}).get("name") or ""),
        "attributes": attributes.model_dump(exclude_none=True),
        # The HTML arrives entity-escaped.
        "description_text": html_to_text(html.unescape(posting.get("content") or "")),
        "ats_updated_at": datetime.fromisoformat(updated_at) if updated_at else None,
    }
    return Posting(**job, content_hash=content_hash(job))  # type: ignore[typeddict-item]


def parse_pay(ranges: list[dict[str, Any]]) -> Salary | None:
    """The span of the ranges (one per area, say) that share the first one's currency"""
    amounts = [
        cents / 100
        for pay in ranges
        if pay["currency_type"] == ranges[0]["currency_type"]
        for cents in (pay.get("min_cents"), pay.get("max_cents"))
        if cents
    ]
    if not amounts or max(amounts) < MIN_ANNUAL_PAY:
        return None
    return Salary(
        min=min(amounts),
        max=max(amounts),
        currency=ranges[0]["currency_type"],
        period="year",
        source="ats",
    )
