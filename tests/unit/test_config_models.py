import json
from pathlib import Path

import pytest

from shared.schemas.screening import ScreeningRules
from shared.settings.pipeline import DEFAULT_PATH, load_pipeline_config
from shared.utils.yaml_input import InvalidInput, parse_yaml

RULES = """
title:
  allow: [software engineer, platform engineer]
  avoid: [machine learning]
  abbreviations: {sr: senior, swe: software engineer}
location:
  accept: [{country: XX, city: Example City}]
  accept_remote: [XX]
  unknown: keep
salary: {currency: XXX, min_annual: 100000, unknown: keep}
work_rights:
  candidate: {status: citizen, needs_sponsorship: false}
experience: {candidate_years: 4, tolerance: 2}
blocked_companies: []
checks:
  pass: [Senior Software Engineer]
  fail: [Machine Learning Engineer]
"""


def test_pipeline_config_loads(tmp_path: Path) -> None:
    path = tmp_path / "pipeline.yaml"
    text = DEFAULT_PATH.read_text().replace("inputs/screening.yaml", "some/key.yaml")
    path.write_text(text)
    assert load_pipeline_config(path).inputs.screening_key == "some/key.yaml"


def test_pipeline_config_rejects_unknown_key(tmp_path: Path) -> None:
    path = tmp_path / "pipeline.yaml"
    path.write_text(DEFAULT_PATH.read_text() + "surprise: true\n")
    with pytest.raises(InvalidInput) as exc:
        load_pipeline_config(path)
    assert exc.value.problems == ["surprise: extra_forbidden"]


def test_screening_rules_load() -> None:
    rules = parse_yaml(ScreeningRules, RULES)
    assert rules.title.allow == ["software engineer", "platform engineer"]
    assert rules.checks.pass_ == ["Senior Software Engineer"]
    assert rules.salary is not None and rules.salary.min_annual == 100000


def test_screening_rules_reject_unknown_key_by_path_only() -> None:
    with pytest.raises(InvalidInput) as exc:
        parse_yaml(ScreeningRules, RULES.replace("unknown: keep\nsalary", "unknwn: keep\nsalary"))
    assert exc.value.problems == ["location.unknwn: extra_forbidden"]


def test_malformed_yaml_is_reported_without_content() -> None:
    with pytest.raises(InvalidInput) as exc:
        parse_yaml(ScreeningRules, "title: [unclosed")
    assert exc.value.problems[0].startswith("<yaml>: malformed")


@pytest.mark.parametrize("section", ["work_rights", "experience"])
def test_judge_decided_rules_have_no_unknown_policy(section: str) -> None:
    text = RULES.replace(
        "experience: {candidate_years: 4, tolerance: 2}",
        "experience: {candidate_years: 4, tolerance: 2, unknown: fail}",
    )
    if section == "work_rights":
        text = RULES.replace(
            "candidate: {status: citizen, needs_sponsorship: false}",
            "candidate: {status: citizen, needs_sponsorship: false}\n  unknown: fail",
        )
    with pytest.raises(InvalidInput) as exc:
        parse_yaml(ScreeningRules, text)
    assert exc.value.problems == [f"{section}.unknown: extra_forbidden"]


def test_ruleset_version_follows_the_rules_not_the_formatting() -> None:
    version = parse_yaml(ScreeningRules, RULES).version
    sections = RULES.strip().split("\nblocked_companies: []\n")[0]
    reformatted = "# comment\nblocked_companies: []\n" + sections.replace(": [", ":   [")
    assert parse_yaml(ScreeningRules, reformatted).version == version  # `checks` dropped too
    assert parse_yaml(ScreeningRules, RULES.replace("100000", "90000")).version != version

    # The SQS message carries the rules as JSON.
    message = json.loads(json.dumps(parse_yaml(ScreeningRules, RULES).model_dump(mode="json")))
    assert ScreeningRules.model_validate(message).version == version
