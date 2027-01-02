"""Validate config/pipeline.yaml and the example inputs against their models."""

import sys
from pathlib import Path

from pydantic import BaseModel

from shared.schemas.companies import CompanyList
from shared.schemas.profile import Profile
from shared.schemas.screening import ScreeningRules
from shared.settings.pipeline import PipelineConfig
from shared.utils.yaml_input import InvalidInput, parse_yaml

ROOT = Path(__file__).resolve().parent.parent
FILES: dict[str, type[BaseModel]] = {
    "config/pipeline.yaml": PipelineConfig,
    "examples/companies.example.yaml": CompanyList,
    "examples/screening.example.yml": ScreeningRules,
    "examples/profile.example.yml": Profile,
}


def main() -> int:
    failed = False
    for name, model in FILES.items():
        try:
            parse_yaml(model, (ROOT / name).read_text())
        except InvalidInput as exc:
            failed = True
            print(f"FAIL  {name}")
            for problem in exc.problems:
                print(f"        {problem}")
        else:
            print(f"ok    {name}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
