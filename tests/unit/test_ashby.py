"""The Ashby client, with synthetic postings shaped like the public API's response."""

from datetime import UTC, datetime
from typing import Any

import pytest

from shared.integrations.ats import ATS_CLIENTS, ashby


def posting(**overrides: Any) -> dict[str, Any]:
    return {
        "id": "00000000-0000-0000-0000-000000000001",
        "title": "Software Engineer",
        "department": "Engineering",
        "team": "Platform",
        "employmentType": "FullTime",
        "location": "Sydney, Australia",
        "secondaryLocations": [],
        "publishedAt": "2026-09-08T16:27:26.694+00:00",
        "isListed": True,
        "isRemote": True,
        "workplaceType": "Hybrid",
        "address": address("Sydney", "NSW", "Australia"),
        "jobUrl": "https://jobs.ashbyhq.com/acme/1",
        "descriptionHtml": "<p>Build &amp; run</p><ul><li><p>Things</p></li></ul>",
        "compensation": {"summaryComponents": []},
    } | overrides


def address(city: str, region: str, country: str) -> dict[str, Any]:
    fields = {"addressLocality": city, "addressRegion": region, "addressCountry": country}
    return {"postalAddress": fields}


def component(**overrides: Any) -> dict[str, Any]:
    return {
        "compensationType": "Salary",
        "interval": "1 YEAR",
        "currencyCode": "AUD",
        "minValue": 160000,
        "maxValue": 180000,
    } | overrides


def test_fetches_listed_postings(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []

    def get_json(url: str, params: dict[str, str]) -> dict[str, Any]:
        calls.append((url, params))
        return {"apiVersion": "1", "jobs": [posting(), posting(id="hidden", isListed=False)]}

    monkeypatch.setattr(ashby, "get_json", get_json)

    [job] = ATS_CLIENTS["ashby"].fetch_jobs("acme co")

    assert calls == [
        (
            "https://api.ashbyhq.com/posting-api/job-board/acme%20co",
            {"includeCompensation": "true"},
        )
    ]
    assert len(job.pop("content_hash")) == 64
    assert job == {
        "ats_job_id": "00000000-0000-0000-0000-000000000001",
        "url": "https://jobs.ashbyhq.com/acme/1",
        "title": "Software Engineer",
        "title_norm": "software engineer",
        # Hybrid, so not remote even though isRemote is true.
        "locations": [
            {"text": "Sydney, Australia", "city": "Sydney", "region": "NSW", "country": "AU"}
        ],
        "attributes": {
            "department": {"value": "Engineering", "source": "ats"},
            "employment_type": {"value": "FullTime", "source": "ats"},
            "workplace_type": {"value": "hybrid", "source": "ats"},
        },
        "description_text": "Build & run\n- Things",
        "ats_updated_at": datetime(2026, 9, 8, 16, 27, 26, 694000, tzinfo=UTC),
    }


def test_remote_job_with_secondary_locations() -> None:
    job = ashby.to_job(
        posting(
            workplaceType="Remote",
            secondaryLocations=[
                {"location": "New Zealand", "address": address("", "", "New Zealand")},
                # The shape shown in Ashby's docs.
                {
                    "location": "Perth",
                    "address": address("Perth", "", "Australia")["postalAddress"],
                },
            ],
        )
    )
    assert [(loc.get("city"), loc["country"], loc["remote"]) for loc in job["locations"]] == [
        ("Sydney", "AU", True),
        (None, "NZ", True),
        ("Perth", "AU", True),
    ]


def test_structured_salary() -> None:
    equity = component(compensationType="EquityCashValue", minValue=None, maxValue=None)
    job = ashby.to_job(posting(compensation={"summaryComponents": [equity, component()]}))
    assert job["attributes"]["salary"] == {
        "min": 160000,
        "max": 180000,
        "currency": "AUD",
        "period": "year",
        "source": "ats",
    }


@pytest.mark.parametrize(
    "compensation",
    [
        None,
        {"summaryComponents": [component(compensationType="Bonus")]},
        {"summaryComponents": [component(minValue=None, maxValue=None)]},
        {"summaryComponents": [component(interval="NONE")]},
        {"summaryComponents": [component(currencyCode=None)]},
    ],
)
def test_no_salary_unless_the_ats_supplies_one(compensation: dict[str, Any] | None) -> None:
    description = "<p>Salary: $160,000 - $180,000 + super</p>"
    job = ashby.to_job(posting(compensation=compensation, descriptionHtml=description))
    assert "salary" not in job["attributes"]


def test_missing_optional_fields_are_absent() -> None:
    job = ashby.to_job(
        posting(department=None, employmentType=None, workplaceType=None, address=None)
    )
    assert job["attributes"] == {}
    assert job["locations"][0]["city"] == "Sydney"
