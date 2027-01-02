import json
from typing import Any

import pytest
from anthropic import transform_schema
from pydantic import ValidationError

from shared.evaluation import add_attributes, drop_unquoted_violations
from shared.schemas.jobs import JobAttributes
from shared.schemas.verdict import Verdict
from shared.scoring import score_verdict
from shared.settings.pipeline import load_pipeline_config
from tests.verdicts import verdict

SCORING = load_pipeline_config().scoring
WEAK = {"level": "weak", "evidence": ""}
FLAG = {"flag": "vague_duties", "quote": "x"}


def parse(**overrides: Any) -> Verdict:
    return Verdict.model_validate(verdict(**overrides))


def test_conforming_verdict_round_trips() -> None:
    parsed = parse()
    assert Verdict.model_validate_json(parsed.model_dump_json()) == parsed


@pytest.mark.parametrize(
    "overrides",
    [
        {"role": {"level": "excellent", "evidence": ""}},
        {"red_flags": [{"flag": "made_up", "quote": "x"}]},
        {"red_flags": [FLAG, FLAG]},
        {"strengths": ["a", "b", "c", "d"]},
        {"confidence": 99},
    ],
)
def test_non_conforming_verdict_is_rejected(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        parse(**overrides)


def test_schema_includes_every_job_attribute() -> None:
    schema = transform_schema(Verdict)
    assert set(schema["$defs"]["JobAttributes"]["properties"]) == set(JobAttributes.model_fields)


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({}, (100.0, True)),
        ({"work_rights": {"status": "violated", "quote": "x"}}, (100.0, False)),
        ({"role": {"level": "partial", "evidence": ""}}, (82.5, True)),
        ({"seniority": {"level": "over", "evidence": ""}, "preference": WEAK}, (71.0, False)),
        ({"red_flags": [FLAG]}, (90.0, True)),
        ({"role": WEAK, "skills": verdict()["skills"] | WEAK, "red_flags": [FLAG]}, (25.0, False)),
    ],
)
def test_score(overrides: dict[str, Any], expected: tuple[float, bool]) -> None:
    assert score_verdict(parse(**overrides), SCORING) == expected


def test_red_flag_penalty_is_capped_and_the_score_never_negative() -> None:
    names = ["vague_duties", "unpaid_overtime", "unpaid_trial_work", "excessive_on_call"]
    flags = [{"flag": name, "quote": "x"} for name in names]
    assert score_verdict(parse(red_flags=flags), SCORING)[0] == 70
    worst = parse(red_flags=flags, role=WEAK, skills=verdict()["skills"] | WEAK, preference=WEAK)
    assert score_verdict(worst, SCORING)[0] == 0


def test_violation_needs_a_quote_from_the_posting() -> None:
    posting = "Applicants must be\n  Australian Citizens."
    checked, invented = drop_unquoted_violations(
        parse(
            work_rights={"status": "violated", "quote": "must be australian citizens"},
            salary={"status": "violated", "quote": "pays 50k"},
            experience={"status": "violated", "quote": " "},
        ),
        posting,
    )
    assert checked.constraints.work_rights.status == "violated"
    assert invented == ["experience", "salary"]
    assert checked.constraints.salary.model_dump() == {"status": "not_stated", "quote": ""}


def test_attributes_fill_gaps_only() -> None:
    stored = {"workplace_type": {"value": "hybrid", "source": "ats"}}
    extracted = JobAttributes.model_validate(
        {
            "workplace_type": {"value": "remote", "source": "llm"},
            "salary": {"min": 160000, "currency": "AUD", "period": "year", "source": "ats"},
            "yoe_min": {"value": 0, "source": "llm"},
            "work_rights": {"value": [], "source": "llm"},
            "department": {"value": "", "source": "llm"},
        }
    )
    merged = add_attributes(stored, extracted)
    assert merged == {
        "workplace_type": {"value": "hybrid", "source": "ats"},
        "salary": {"min": 160000, "currency": "AUD", "period": "year", "source": "llm"},
        "yoe_min": {"value": 0, "source": "llm"},
    }
    assert json.loads(JobAttributes.model_validate(merged).model_dump_json(exclude_none=True))

    no_amount = {"salary": {"currency": "AUD", "period": "year", "source": "llm"}}
    assert add_attributes({}, JobAttributes.model_validate(no_amount)) == {}


def test_attributes_reject_an_unknown_field() -> None:
    with pytest.raises(ValidationError):
        JobAttributes.model_validate({"perks": {"value": "x", "source": "ats"}})
