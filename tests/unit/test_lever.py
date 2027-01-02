"""The Lever client, with synthetic postings shaped like the public API's response."""

from datetime import UTC, datetime
from typing import Any

import pytest

from shared.integrations.ats import ATS_CLIENTS, lever


def posting(**overrides: Any) -> dict[str, Any]:
    return {
        "id": "00000000-0000-0000-0000-000000000001",
        "text": "Software Engineer ",
        "hostedUrl": "https://jobs.lever.co/acme/1",
        "createdAt": 1788199939703,
        "categories": {
            "commitment": "Full Time",
            "department": "Engineering",
            "location": "Sydney, NSW",
            "team": "Platform",
            "allLocations": ["Sydney, NSW", "Melbourne"],
        },
        "country": "AU",
        "workplaceType": "hybrid",
        "description": "<div>Build &amp; run</div>",
        "lists": [{"text": "R&D skills:", "content": "\n<li>Python</li>\n<li>SQL</li>\n"}],
        "additional": "<div>Apply now</div>",
        "salaryRange": {
            "min": 160000,
            "max": 180000,
            "currency": "AUD",
            "interval": "per-year-salary",
        },
    } | overrides


def test_fetches_every_page(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []

    def get_json(url: str, params: dict[str, str]) -> list[dict[str, Any]]:
        calls.append((url, params["skip"]))
        # Pages smaller than asked for must not end the listing early.
        skip = int(params["skip"])
        return [posting(id=str(i)) for i in range(5)][skip : skip + 2]

    monkeypatch.setattr(lever, "get_json", get_json)

    jobs = ATS_CLIENTS["lever"].fetch_jobs("acme co")

    assert [job["ats_job_id"] for job in jobs] == ["0", "1", "2", "3", "4"]
    url = "https://api.lever.co/v0/postings/acme%20co"
    assert calls == [(url, "0"), (url, "2"), (url, "4"), (url, "5")]


def test_normalized_fields() -> None:
    job = lever.to_job(posting())
    assert len(job.pop("content_hash")) == 64
    assert job == {
        "ats_job_id": "00000000-0000-0000-0000-000000000001",
        "url": "https://jobs.lever.co/acme/1",
        "title": "Software Engineer",
        "title_norm": "software engineer",
        "locations": [
            {"text": "Sydney, NSW", "city": "Sydney", "region": "NSW", "country": "AU"},
            {"text": "Melbourne", "city": "Melbourne", "region": "VIC", "country": "AU"},
        ],
        "attributes": {
            "department": {"value": "Engineering", "source": "ats"},
            "employment_type": {"value": "Full Time", "source": "ats"},
            "workplace_type": {"value": "hybrid", "source": "ats"},
            "salary": {
                "min": 160000,
                "max": 180000,
                "currency": "AUD",
                "period": "year",
                "source": "ats",
            },
        },
        "description_text": "Build & run\n\nR&D skills:\n- Python\n- SQL\n\nApply now",
        "ats_updated_at": datetime(2026, 8, 31, 18, 12, 19, 703000, tzinfo=UTC),
    }


@pytest.mark.parametrize(
    ("location", "country", "expected"),
    [
        ("Toronto, Ontario", "CA", {"country": "CA"}),  # not a country name parse_locations knows
        ("Perth", "GB", {"country": "GB"}),
        ("London, UK", "GB", {"country": "GB"}),
        ("Remote", "AU", {"country": "AU", "remote": True}),
        ("Somewhere nice", None, {}),
    ],
)
def test_country_belongs_to_the_primary_location(
    location: str, country: str | None, expected: dict[str, Any]
) -> None:
    categories = {"location": location, "allLocations": [location]}
    job = lever.to_job(posting(categories=categories, country=country))
    assert job["locations"] == [{"text": location} | expected]


def test_remote_marks_every_location() -> None:
    job = lever.to_job(posting(workplaceType="remote"))
    assert [location["remote"] for location in job["locations"]] == [True, True]


@pytest.mark.parametrize(
    ("raw", "expected"), [("on-site", "onsite"), ("onsite", "onsite"), ("unspecified", None)]
)
def test_workplace_type(raw: str, expected: str | None) -> None:
    attributes = lever.to_job(posting(workplaceType=raw))["attributes"]
    assert attributes.get("workplace_type", {}).get("value") == expected


@pytest.mark.parametrize(
    ("salary_range", "period"),
    [
        ({"min": 60, "max": 80, "currency": "AUD", "interval": "per-hour-wage"}, "hour"),
        ({"min": 60, "max": 80, "currency": "AUD", "interval": "one-time"}, None),
        ({"min": None, "max": None, "currency": "AUD", "interval": "per-year-salary"}, None),
        (None, None),
    ],
)
def test_salary_only_from_a_usable_range(
    salary_range: dict[str, Any] | None, period: str | None
) -> None:
    description = "<p>Salary: $160,000 - $180,000 + super</p>"
    job = lever.to_job(posting(salaryRange=salary_range, description=description))
    assert job["attributes"].get("salary", {}).get("period") == period
