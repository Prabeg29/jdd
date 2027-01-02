from pathlib import Path

from ingest.screening import screen
from shared.models import Job
from shared.prompt import job_message, request_params, serialize_params
from shared.schemas.profile import Profile
from shared.schemas.screening import ScreeningRules
from shared.settings.pipeline import load_pipeline_config
from shared.utils.yaml_input import parse_yaml

LLM = load_pipeline_config().llm
PROFILE = Path("examples/profile.example.yml").read_text()
RULES = parse_yaml(ScreeningRules, Path("examples/screening.example.yml").read_text())
SNAPSHOT = Path("tests/fixtures/prompt.txt")


def version(profile: str = PROFILE, llm: object = LLM) -> str:
    return serialize_params(request_params(parse_yaml(Profile, profile), llm))[0]


def test_rendered_prompt() -> None:
    """After a deliberate change, delete tests/fixtures/prompt.txt, run this and review the diff"""
    job = Job(
        title="Software Engineer",
        locations=[{"text": "Somewhere"}],
        attributes={
            "workplace_type": {"value": "hybrid", "source": "ats"},
            "yoe_min": {"value": 9, "source": "llm"},
        },
        description_text="Build {things}.",
    )
    job.screening = screen(
        "acme", "software engineer", job.locations, job.attributes, RULES
    ).model_dump(mode="json")
    params = request_params(parse_yaml(Profile, PROFILE), LLM)
    text = f"{params['system'][0]['text']}\n=== user ===\n{job_message(job, 'Acme')}\n"

    if not SNAPSHOT.exists():
        SNAPSHOT.write_text(text)
    assert text == SNAPSHOT.read_text()
    assert "yoe_min 9" not in text and "value 9" not in text


def test_version_follows_the_prompt_the_profile_and_the_parameters() -> None:
    assert version() == version("# comment\n" + PROFILE)
    assert version() == version(llm=LLM.model_copy(update={"model": "other"}))
    versions = {
        version(),
        version(PROFILE.replace("did example things", "did more")),
        version(PROFILE.replace("work_mode: hybrid", "work_mode: remote")),
        version(llm=LLM.model_copy(update={"effort": "high"})),
    }
    assert len(versions) == 4
