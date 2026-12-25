"""What every ATS adapter provides, so ingest treats them all alike."""

from datetime import datetime
from typing import Any, Protocol, TypedDict


class Posting(TypedDict):
    """One normalized posting. The keys are columns of ``jobs``."""

    ats_job_id: str
    url: str
    title: str
    title_norm: str
    locations: list[dict[str, Any]]
    attributes: dict[str, Any]
    description_text: str
    ats_updated_at: datetime | None
    content_hash: str


class AtsClient(Protocol):
    def fetch_jobs(self, board_token: str) -> list[Posting]:
        """Every published posting on the board, or raise FetchFailed"""
        ...
