import pytest

import validate_config
from shared.schemas.companies import CompanyList
from shared.utils.yaml_input import InvalidInput, parse_yaml

ACME = "{name: Acme, ats: lever, board: acme}"


def test_examples_and_pipeline_config_are_valid() -> None:
    assert validate_config.main() == 0


@pytest.mark.parametrize(
    ("entry", "problem"),
    [
        ("{name: Globex, ats: lever}", "companies.1.board: missing"),
        ("{name: Globex, ats: workday, board: globex}", "companies.1.ats: literal_error"),
        (
            "{name: Globex, ats: lever, board: globex, url: x}",
            "companies.1.url: extra_forbidden",
        ),
        (
            "{name: ACME., ats: ashby, board: other}",
            "companies: entries 0 and 1 have the same name",
        ),
        (
            "{name: Globex, ats: lever, board: acme}",
            "companies: entries 0 and 1 have the same ats and board",
        ),
    ],
)
def test_invalid_entry(entry: str, problem: str) -> None:
    with pytest.raises(InvalidInput) as exc:
        parse_yaml(CompanyList, f"companies:\n  - {ACME}\n  - {entry}\n")
    assert exc.value.problems == [problem]
