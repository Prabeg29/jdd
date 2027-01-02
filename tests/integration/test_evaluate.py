"""evaluate.main.handler against local Postgres, with fake S3 and Anthropic clients."""

import io
import json
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from botocore.exceptions import ClientError
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from evaluate import main
from shared.models import Company, Evaluation, Job
from tests.verdicts import verdict

PROFILE = Path("examples/profile.example.yml").read_text()
NOW = datetime.now(UTC)
USAGE = SimpleNamespace(
    input_tokens=1000,
    cache_creation_input_tokens=2000,
    cache_read_input_tokens=None,
    output_tokens=500,
)
# 1000 x $2 + 2000 x $2.5 + 500 x $10, per million
USAGE_COST = 0.012


class FakeS3:
    def __init__(self) -> None:
        self.profile: str | None = PROFILE
        self.puts: dict[str, bytes] = {}
        self.put_error: Exception | None = None

    def get_object(self, Bucket: str, Key: str) -> dict[str, Any]:  # noqa: N803
        if self.profile is None:
            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
        return {"Body": io.BytesIO(self.profile.encode())}

    def put_object(self, Bucket: str, Key: str, Body: bytes) -> None:  # noqa: N803
        if self.put_error:
            raise self.put_error
        self.puts[Key] = Body


class FakeBatches:
    """Stands in for client.messages.batches; `answers` maps job titles to a result."""

    def __init__(self) -> None:
        self.created: list[list[dict[str, Any]]] = []
        self.ended = True
        self.archived_at: datetime | None = None
        self.create_error: Exception | None = None
        self.answers: dict[str, Any] = {}

    def create(self, requests: list[dict[str, Any]]) -> Any:
        if self.create_error:
            raise self.create_error
        self.created.append(requests)
        return SimpleNamespace(id=f"batch-{len(self.created)}")

    def retrieve(self, batch_id: str) -> Any:
        return SimpleNamespace(
            processing_status="ended" if self.ended else "in_progress",
            archived_at=self.archived_at,
            ended_at=NOW,
        )

    def results(self, batch_id: str) -> list[Any]:
        requests = self.created[int(batch_id.removeprefix("batch-")) - 1]
        return [
            SimpleNamespace(
                custom_id=request["custom_id"],
                result=self.answers.get(title(request), succeeded()),
            )
            for request in reversed(requests)
        ]


def title(request: dict[str, Any]) -> str:
    return request["params"]["messages"][0]["content"].split("Title: ")[1].split("\n")[0]


def succeeded(text: str | None = None, stop_reason: str = "end_turn") -> Any:
    text = json.dumps(verdict()) if text is None else text
    blocks = [SimpleNamespace(type="thinking"), SimpleNamespace(type="text", text=text)]
    message = SimpleNamespace(content=blocks, stop_reason=stop_reason, usage=USAGE)
    return SimpleNamespace(type="succeeded", message=message)


def errored(kind: str) -> Any:
    return SimpleNamespace(type="errored", error=SimpleNamespace(error=SimpleNamespace(type=kind)))


@pytest.fixture(autouse=True)
def database(monkeypatch: pytest.MonkeyPatch, clean_engine: Engine) -> None:
    factory = sessionmaker(bind=clean_engine, expire_on_commit=False)
    monkeypatch.setattr(main, "SessionLocal", factory)


@pytest.fixture(autouse=True)
def s3(monkeypatch: pytest.MonkeyPatch) -> FakeS3:
    fake = FakeS3()
    monkeypatch.setattr(main, "s3_client", fake)
    return fake


@pytest.fixture(autouse=True)
def batches(monkeypatch: pytest.MonkeyPatch) -> FakeBatches:
    fake = FakeBatches()
    client = SimpleNamespace(messages=SimpleNamespace(batches=fake))
    monkeypatch.setattr(main, "anthropic_client", client)
    return fake


@pytest.fixture
def company(session: Session) -> Company:
    company = Company(
        name="Acme", slug="acme", ats="greenhouse", board_token="acme", last_fetch_at=NOW
    )
    session.add(company)
    session.commit()
    return company


@pytest.fixture
def add_job(session: Session, company: Company) -> Any:
    def add(name: str, outcome: str = "candidate", **overrides: Any) -> Job:
        values = {
            "company_id": company.id,
            "ats": "greenhouse",
            "ats_job_id": name,
            "url": "https://example.com",
            "title": name,
            "title_norm": name,
            "locations": [{"text": "Sydney"}],
            "attributes": {},
            "description_text": "Citizens only. Build things.",
            "content_hash": f"hash-{name}",
            "ats_updated_at": NOW,
            "first_seen_at": NOW,
            "last_seen_at": NOW,
            "is_backlog": False,
            "screening": {
                "outcome": outcome,
                "rules": [{"rule": "work_rights", "outcome": "unknown", "detail": "citizen"}],
                "ruleset_version": "v1",
                "screened_at": NOW.isoformat(),
            },
        }
        job = Job(**values | overrides)
        session.add(job)
        session.commit()
        return job

    return add


def configure(monkeypatch: pytest.MonkeyPatch, section: str, **values: Any) -> None:
    changed = getattr(main.config, section).model_copy(update=values)
    monkeypatch.setattr(main, "config", main.config.model_copy(update={section: changed}))


def run() -> dict[str, Any]:
    return main.handler({}, None)


def submitted(batches: FakeBatches) -> list[str]:
    """Titles in the batches created since the last call, without forgetting the batches"""
    titles = [title(request) for requests in batches.created for request in requests]
    new = titles[getattr(batches, "seen", 0) :]
    batches.seen = len(titles)
    return new


def only(session: Session) -> Evaluation:
    session.expire_all()
    return session.scalars(select(Evaluation)).one()


def test_submits_then_collects_and_scores(
    session: Session, add_job: Any, batches: FakeBatches, s3: FakeS3
) -> None:
    job = add_job("A")
    assert run() == {"statusCode": 200, "message": "Collected 0, submitted 1"}

    evaluation = only(session)
    [[request]] = batches.created
    params = request["params"]
    assert request["custom_id"] == str(evaluation.id)
    assert (params["model"], params["max_tokens"]) == ("claude-opus-5-5", 8000)
    assert params["output_config"]["effort"] == "low"
    assert params["output_config"]["format"]["type"] == "json_schema"
    assert params["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert "- work_rights: citizen" in params["messages"][0]["content"]
    assert (evaluation.status, evaluation.attempts) == ("pending", 1)
    assert evaluation.provider_batch_id == "batch-1"
    assert evaluation.cost_usd > 0.03

    [(key, body)] = s3.puts.items()
    assert key == f"prompts/{evaluation.prompt_version}.json"
    shared = {k: v for k, v in params.items() if k not in ("model", "messages")}
    assert json.loads(body) == shared

    batches.answers["A"] = succeeded(
        json.dumps(
            verdict(
                attributes={
                    "salary": {
                        "min": 160000,
                        "max": 180000,
                        "currency": "AUD",
                        "period": "year",
                        "source": "llm",
                    }
                }
            )
        )
    )
    assert run()["message"] == "Collected 1, submitted 0"
    evaluation = only(session)
    assert (evaluation.status, evaluation.score, evaluation.is_match) == ("succeeded", 100, True)
    assert evaluation.verdict["summary"] == "A good fit"
    assert float(evaluation.cost_usd) == USAGE_COST
    session.refresh(job)
    assert job.attributes["salary"]["source"] == "llm"

    # Judged already, so nothing more is ever sent for it.
    assert run()["message"] == "Collected 0, submitted 0"


def test_batch_still_running_is_left_alone(
    session: Session, add_job: Any, batches: FakeBatches
) -> None:
    add_job("A")
    run()
    batches.ended = False
    assert run()["message"] == "Collected 0, submitted 0"
    assert only(session).status == "pending"


def test_several_ended_batches_are_collected_together(
    session: Session, add_job: Any, batches: FakeBatches
) -> None:
    batches.ended = False
    add_job("A")
    run()
    add_job("B")
    run()
    batches.ended = True
    batches.answers["B"] = succeeded("", "refusal")

    assert run()["message"] == "Collected 2, submitted 0"
    evaluations = session.scalars(select(Evaluation).order_by(Evaluation.id)).all()
    assert [(e.provider_batch_id, e.status) for e in evaluations] == [
        ("batch-1", "succeeded"),
        ("batch-2", "refused"),
    ]


def test_invented_violation_is_dropped_and_a_quoted_one_kept(
    session: Session, add_job: Any, batches: FakeBatches, caplog: pytest.LogCaptureFixture
) -> None:
    add_job("A")
    run()
    batches.answers["A"] = succeeded(
        json.dumps(
            verdict(
                work_rights={"status": "violated", "quote": "citizens  ONLY"},
                salary={"status": "violated", "quote": "pays 50k"},
            )
        )
    )
    run()
    constraints = only(session).verdict["constraints"]
    assert constraints["work_rights"]["status"] == "violated"
    assert constraints["salary"]["status"] == "not_stated"
    assert only(session).is_match is False
    [warning] = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert warning.constraints == ["salary"]


def test_job_changed_while_pending(session: Session, add_job: Any, batches: FakeBatches) -> None:
    job = add_job("A")
    run()
    job.content_hash, job.description_text = "new", "Something else"
    session.commit()
    violated = {"status": "violated", "quote": "gone"}
    attributes = {"yoe_min": {"value": 3, "source": "llm"}}
    batches.answers["A"] = succeeded(json.dumps(verdict(salary=violated, attributes=attributes)))

    # The old verdict is stored as it was judged, and the new content is judged too.
    assert run()["message"] == "Collected 1, submitted 1"
    session.expire_all()
    old, new = session.scalars(select(Evaluation).order_by(Evaluation.id))
    assert old.verdict["constraints"]["salary"] == violated
    assert (new.job_content_hash, new.status) == ("new", "pending")
    assert job.attributes == {}


@pytest.mark.parametrize(
    ("answer", "status", "cost"),
    [
        (succeeded("", "refusal"), "refused", USAGE_COST),
        (succeeded("not json"), "failed", USAGE_COST),
        (succeeded('{"role"', "max_tokens"), "failed", USAGE_COST),
        (errored("invalid_request_error"), "failed", 0),
    ],
)
def test_final_failures_are_not_retried(
    session: Session, add_job: Any, batches: FakeBatches, answer: Any, status: str, cost: float
) -> None:
    add_job("A")
    run()
    batches.answers["A"] = answer
    assert run()["message"] == "Collected 1, submitted 0"
    evaluation = only(session)
    assert (evaluation.status, float(evaluation.cost_usd)) == (status, cost)
    assert not evaluation.is_match


@pytest.mark.parametrize("answer", [errored("api_error"), SimpleNamespace(type="expired")])
def test_unprocessed_requests_are_retried_until_attempts_run_out(
    session: Session, add_job: Any, batches: FakeBatches, answer: Any
) -> None:
    add_job("A", first_seen_at=NOW - timedelta(days=30))
    run()
    batches.answers["A"] = answer
    assert run()["message"] == "Collected 1, submitted 1"
    evaluation = only(session)
    assert (evaluation.status, evaluation.attempts) == ("pending", 2)
    assert evaluation.provider_batch_id == "batch-2"

    assert run()["message"] == "Collected 1, submitted 0"
    assert (only(session).status, only(session).cost_usd) == ("failed", 0)


def test_results_deleted_by_the_provider_are_judged_again(
    session: Session, add_job: Any, batches: FakeBatches
) -> None:
    add_job("A")
    run()
    batches.archived_at = NOW
    assert run()["message"] == "Collected 1, submitted 1"


def test_only_open_candidates_of_enabled_companies(
    session: Session, company: Company, add_job: Any, batches: FakeBatches
) -> None:
    add_job("candidate")
    add_job("screened out", outcome="screened_out")
    add_job("unscreened", screening=None)
    add_job("closed", last_seen_at=NOW - timedelta(days=1))
    run()
    assert submitted(batches) == ["candidate"]

    add_job("new")
    company.enabled = False
    session.commit()
    run()
    assert submitted(batches) == []


def test_daily_cap_takes_the_newest_and_counts_the_whole_day(
    session: Session, add_job: Any, batches: FakeBatches, monkeypatch: pytest.MonkeyPatch
) -> None:
    configure(monkeypatch, "llm", daily_cap=2)
    for age in (3, 1, 2):
        add_job(f"{age} days", ats_updated_at=NOW - timedelta(days=age))
    run()
    assert submitted(batches) == ["1 days", "2 days"]
    run()
    assert submitted(batches) == []

    for evaluation in session.scalars(select(Evaluation)):
        evaluation.submitted_at -= timedelta(days=2)
    session.commit()
    run()
    assert submitted(batches) == ["3 days"]


def test_backlog_has_its_own_window_and_cap(
    add_job: Any, batches: FakeBatches, monkeypatch: pytest.MonkeyPatch
) -> None:
    configure(monkeypatch, "llm", daily_cap=1, backlog_cap=2)
    add_job("daily")
    for age in (20, 5, 4, 3):
        add_job(f"backlog {age}", is_backlog=True, ats_updated_at=NOW - timedelta(days=age))
    run()
    assert submitted(batches) == ["daily", "backlog 3", "backlog 4"]


def test_new_profile_rejudges_only_recent_jobs(
    session: Session, add_job: Any, batches: FakeBatches, s3: FakeS3
) -> None:
    add_job("recent", first_seen_at=NOW - timedelta(days=6))
    add_job("older", first_seen_at=NOW - timedelta(days=8))
    run()
    assert sorted(submitted(batches)) == ["older", "recent"]

    s3.profile = "# only a comment\n" + PROFILE
    run()
    assert submitted(batches) == []

    s3.profile = PROFILE.replace("work_mode: hybrid", "work_mode: remote")
    run()
    assert submitted(batches) == ["recent"]
    assert len(s3.puts) == 2


def test_budget_holds_back_until_the_next_month(
    session: Session,
    add_job: Any,
    batches: FakeBatches,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    add_job("spent")
    run()
    evaluation = only(session)
    evaluation.status, evaluation.cost_usd = "failed", main.config.llm.monthly_budget_usd
    session.commit()
    submitted(batches)
    add_job("A")
    add_job("B")
    run()
    assert submitted(batches) == []
    [warning] = [r for r in caplog.records if r.message == "Monthly budget reached"]
    assert warning.held_back == 2

    evaluation.submitted_at = NOW - timedelta(days=32)
    session.commit()
    run()
    assert sorted(submitted(batches)) == ["A", "B"]


def test_budget_is_checked_per_request(
    add_job: Any, batches: FakeBatches, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_job("A")
    add_job("B")
    configure(monkeypatch, "llm", monthly_budget_usd=0.06)
    run()
    assert len(submitted(batches)) == 1


@pytest.mark.parametrize("profile", [None, PROFILE.replace("summary:", "sumary:")])
def test_unusable_profile_submits_nothing_but_still_collects(
    session: Session,
    add_job: Any,
    batches: FakeBatches,
    s3: FakeS3,
    caplog: pytest.LogCaptureFixture,
    profile: str | None,
) -> None:
    add_job("A")
    run()
    add_job("B")
    s3.profile = profile
    assert run()["message"] == "Collected 1, submitted 0"
    [warning] = [r for r in caplog.records if r.levelno == logging.WARNING]
    if profile:
        assert warning.problems == ["resume.summary: missing", "resume.sumary: extra_forbidden"]
    else:
        assert warning.message.startswith("Profile missing")


def test_logs_hold_no_profile_or_posting_content(
    add_job: Any, caplog: pytest.LogCaptureFixture
) -> None:
    add_job("A")
    with caplog.at_level(logging.DEBUG):
        run()
        run()
    logged = " ".join(str(record.__dict__) for record in caplog.records)
    for content in ("Example engineer", "Example dealbreaker", "Build things", "A good fit"):
        assert content not in logged


@pytest.mark.parametrize("failing", ["prompt", "batch"])
def test_failed_submission_leaves_the_candidates_eligible(
    session: Session, add_job: Any, batches: FakeBatches, s3: FakeS3, failing: str
) -> None:
    add_job("A")
    if failing == "prompt":
        s3.put_error = ClientError({"Error": {"Code": "AccessDenied"}}, "PutObject")
    else:
        batches.create_error = RuntimeError("overloaded")
    with pytest.raises((ClientError, RuntimeError)):
        run()
    assert batches.created == []
    assert session.scalar(select(func.count()).select_from(Evaluation)) == 0

    s3.put_error = batches.create_error = None
    assert run()["message"] == "Collected 0, submitted 1"


def test_changed_scoring_rescores_without_the_model(
    session: Session, add_job: Any, batches: FakeBatches, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_job("A")
    run()
    partial = {"level": "partial", "evidence": ""}
    batches.answers["A"] = succeeded(json.dumps(verdict(role=partial)))
    run()
    assert (only(session).score, only(session).is_match) == (82.5, True)

    configure(monkeypatch, "scoring", threshold=90)
    run()
    assert (only(session).score, only(session).is_match) == (82.5, False)
    assert only(session).scoring_version == main.config.scoring.version
    assert len(batches.created) == 1


def test_overlapping_run_exits_without_submitting(
    clean_engine: Engine, add_job: Any, batches: FakeBatches
) -> None:
    add_job("A")
    with clean_engine.begin() as other:
        other.execute(select(func.pg_advisory_xact_lock(main.LOCK_ID)))
        assert run()["message"] == "Already running"
    assert batches.created == []
    assert run()["message"] == "Collected 0, submitted 1"
