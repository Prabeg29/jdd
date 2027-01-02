from pathlib import Path

import pytest
import yaml

from shared.prompt import render_yaml
from shared.schemas.profile import Profile
from shared.utils.yaml_input import InvalidInput, parse_yaml

EXAMPLE = Path("examples/profile.example.yml").read_text()


def rendered(text: str) -> str:
    profile = parse_yaml(Profile, text)
    return render_yaml(profile.resume) + render_yaml(profile.preferences)


def test_only_content_changes_the_rendered_profile() -> None:
    reordered = "# a comment\n" + yaml.safe_dump(yaml.safe_load(EXAMPLE), sort_keys=True, indent=6)
    assert reordered != EXAMPLE
    assert rendered(reordered) == rendered(EXAMPLE)

    assert rendered(EXAMPLE.replace("did example things", "did more")) != rendered(EXAMPLE)
    assert rendered(EXAMPLE.replace("work_mode: hybrid", "work_mode: remote")) != rendered(EXAMPLE)


@pytest.mark.parametrize(
    ("old", "new", "problem"),
    [
        ("resume:\n", "resume:\n  email: a@b.example\n", "resume.email: extra_forbidden"),
        ("  target_roles: [Example Role]\n", "", "preferences.target_roles: missing"),
        ("    - company: Example Co\n", "    - company: 7\n", "resume.experience.0.company: "),
        ("resume:\n", "resume: [\n", "<yaml>: malformed"),
    ],
)
def test_problems_name_the_field_and_never_the_value(old: str, new: str, problem: str) -> None:
    assert old in EXAMPLE
    with pytest.raises(InvalidInput) as exc:
        parse_yaml(Profile, EXAMPLE.replace(old, new))
    assert exc.value.problems[0].startswith(problem)
    assert "a@b.example" not in str(exc.value)


def test_missing_section() -> None:
    with pytest.raises(InvalidInput) as exc:
        parse_yaml(Profile, EXAMPLE.split("preferences:")[0])
    assert exc.value.problems == ["preferences: missing"]
