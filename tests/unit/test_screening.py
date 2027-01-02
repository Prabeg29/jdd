"""The rule engine, with synthetic rules."""

from pathlib import Path
from typing import Any

import pytest

from ingest.screening import failed_checks, location_rule, salary_rule, screen, title_rule
from shared.schemas.jobs import Salary
from shared.schemas.screening import (
    LocationRules,
    SalaryRules,
    ScreeningRules,
    TitleChecks,
    TitleRules,
)
from shared.utils.yaml_input import parse_yaml

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = parse_yaml(ScreeningRules, (ROOT / "examples/screening.example.yml").read_text())


def test_golden_titles() -> None:
    checks = parse_yaml(TitleChecks, (ROOT / "tests/fixtures/titles.yaml").read_text())
    assert checks.pass_ and checks.fail
    assert failed_checks(EXAMPLE) == []
    assert failed_checks(EXAMPLE.model_copy(update={"checks": checks})) == []


def test_title_details() -> None:
    rules = TitleRules(allow=["software engineer"], avoid=["machine learning"])
    assert title_rule("Software Engineer, Machine Learning", rules).detail == (
        "matched avoid phrase 'machine learning'"
    )
    assert (
        title_rule("Software Engineer", rules).detail == "matched allow phrase 'software engineer'"
    )
    assert title_rule("Accountant", rules).detail == "matched no allow phrase"


def test_multi_word_abbreviation_applies_to_titles_and_phrases() -> None:
    rules = TitleRules(allow=["Back-End Engineer"], abbreviations={"back end": "backend", "!": "x"})
    assert title_rule("Backend Engineer", rules).outcome == "pass"
    assert title_rule("Back-end Engineer", rules).outcome == "pass"


SYDNEY = {"text": "Sydney", "city": "Sydney", "region": "NSW", "country": "AU"}
MELBOURNE = {"text": "Melbourne", "city": "Melbourne", "region": "VIC", "country": "AU"}
US_REMOTE = {"text": "Remote, US", "country": "US", "remote": True}
AU_REMOTE = {"text": "Remote - Australia", "country": "AU", "remote": True}
AUSTRALIA = {"text": "Australia", "country": "AU"}
UNRECOGNIZED = {"text": "Somewhere nice"}


@pytest.mark.parametrize(
    ("locations", "outcome"),
    [
        ([MELBOURNE, SYDNEY], "pass"),
        ([MELBOURNE], "fail"),
        ([AU_REMOTE], "pass"),
        ([MELBOURNE | {"remote": True}], "pass"),
        ([US_REMOTE], "fail"),
        ([US_REMOTE, UNRECOGNIZED], "fail"),  # every known location is outside
        ([], "unknown"),
        ([UNRECOGNIZED], "unknown"),
        ([{"text": "Remote", "remote": True}], "unknown"),
        ([AUSTRALIA, US_REMOTE], "unknown"),  # could be Sydney
    ],
)
def test_location_rule(locations: list[dict[str, Any]], outcome: str) -> None:
    rules = LocationRules(accept=[{"country": "AU", "city": "sydney"}], accept_remote=["AU"])
    assert location_rule(locations, rules).outcome == outcome


def test_location_rule_accepts_countries_and_spelled_out_regions() -> None:
    assert location_rule([US_REMOTE], LocationRules(accept=[{"country": "US"}])).outcome == "pass"
    region = LocationRules(accept=[{"country": "AU", "region": "New South Wales"}])
    assert location_rule([SYDNEY], region).outcome == "pass"
    assert location_rule([MELBOURNE], region).outcome == "fail"
    assert location_rule([], LocationRules(unknown="fail")).outcome == "fail"


def pay(low: float | None, high: float | None, **overrides: Any) -> Salary:
    fields = {"min": low, "max": high, "currency": "AUD", "period": "year", "source": "ats"}
    return Salary(**fields | overrides)


@pytest.mark.parametrize(
    ("salary", "outcome"),
    [
        (pay(70000, 80000), "fail"),
        (pay(90000, 110000), "pass"),
        (pay(None, 100000), "pass"),
        (pay(90000, None), "fail"),
        (pay(200000, 300000, currency="USD"), "unknown"),
        (pay(60, 80, period="hour"), "unknown"),
        (pay(70000, 80000, source="llm"), "unknown"),
        (None, "unknown"),
    ],
)
def test_salary_rule(salary: Salary | None, outcome: str) -> None:
    rules = SalaryRules(currency="AUD", min_annual=100000)
    assert salary_rule(salary, rules).outcome == outcome
    if outcome == "unknown":
        strict = rules.model_copy(update={"unknown": "fail"})
        assert salary_rule(salary, strict).outcome == "fail"


def screen_example(title: str = "Software Engineer", slug: str = "acme") -> Any:
    return screen(
        slug, title, [{"text": "X", "city": "Example City", "country": "XX"}], {}, EXAMPLE
    )


def test_unknown_rules_keep_a_candidate_and_carry_their_settings() -> None:
    result = screen_example()
    assert result.outcome == "candidate"
    assert result.ruleset_version == EXAMPLE.version
    rules = {r.rule: (r.outcome, r.detail) for r in result.rules}
    assert {rule: outcome for rule, (outcome, _) in rules.items()} == {
        "blocked_company": "pass",
        "title": "pass",
        "location": "pass",
        "salary": "unknown",
        "work_rights": "unknown",
        "experience": "unknown",
    }
    assert rules["work_rights"][1] == (
        "candidate status 'example-status', does not need sponsorship"
    )
    assert rules["experience"][1] == "candidate has 4 years, tolerance 2"


def test_one_failing_rule_screens_out_and_the_rest_still_run() -> None:
    result = screen_example(title="Accountant")
    assert result.outcome == "screened_out"
    assert len(result.rules) == 6


def test_blocked_company_matches_the_normalized_name() -> None:
    result = screen_example(slug="blocked-example-co")
    assert result.outcome == "screened_out"
    assert result.rules[0].detail == "blocked company"
