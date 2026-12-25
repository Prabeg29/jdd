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
from shared.schemas.jobs import JobAttributes, TextAttribute


class Greenhouse:
    def fetch_jobs(self, board_token: str) -> list[Posting]:
        """Every published posting on the board"""
        url = f"https://boards-api.greenhouse.io/v1/boards/{quote(board_token, safe='')}/jobs"
        return [to_job(posting) for posting in get_json(url, {"content": "true"})["jobs"]]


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
    return Posting(**job, content_hash=content_hash(job))
