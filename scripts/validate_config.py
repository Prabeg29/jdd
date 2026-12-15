"""Validate config/pipeline.yaml and the example screening rules against their models."""

import sys
from pathlib import Path

from shared.settings.pipeline import PipelineConfig
from shared.settings.screening import ScreeningRules
from shared.utils.yaml_input import InvalidInput, parse_yaml

ROOT = Path(__file__).resolve().parent.parent
FILES = {
    "config/pipeline.yaml": PipelineConfig,
    "examples/screening.example.yml": ScreeningRules,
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
