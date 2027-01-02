import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import boto3
from anthropic import Anthropic
from anthropic.types import Message
from botocore.exceptions import ClientError
from pydantic import ValidationError
from sqlalchemy import Row, and_, exists, func, or_, select
from sqlalchemy.orm import contains_eager

from shared.evaluation import (
    actual_cost,
    add_attributes,
    drop_unquoted_violations,
    estimate_cost,
)
from shared.models import Company, Evaluation, Job
from shared.prompt import job_message, posting_text, request_params, serialize_params
from shared.schemas.profile import Profile
from shared.schemas.verdict import Verdict
from shared.scoring import score_verdict
from shared.settings.base import settings
from shared.settings.pipeline import pipeline_config
from shared.utils.session import SessionLocal
from shared.utils.yaml_input import InvalidInput, field_paths, parse_yaml

s3_client = boto3.client("s3", region_name=settings.aws.region)
api_key = settings.anthropic.api_key
anthropic_client = Anthropic(api_key=api_key.get_secret_value() if api_key else None)

# Lambda formats log records as JSON (log_format = "JSON" in infra/<service>/lambda.tf)
logger = logging.getLogger()
logger.setLevel("INFO")

config = pipeline_config()
# Any fixed number that no other function uses for its lock
LOCK_ID = 1


def load_profile() -> Profile | None:
    """Read the candidate's profile from S3, or None if it is unusable"""
    try:
        response = s3_client.get_object(Bucket=settings.aws.bucket, Key=config.inputs.profile_key)
        return parse_yaml(Profile, response["Body"].read())
    except ClientError as e:
        logger.warning(
            "Profile missing, nothing will be submitted",
            extra={"error": e.response["Error"]["Code"]},
        )
    except InvalidInput as e:
        logger.warning("Profile invalid, nothing will be submitted", extra={"problems": e.problems})
    return None


def store_message(evaluation: Evaluation, message: Message) -> None:
    """Store what the judge answered: a scored verdict, a refusal or a failure"""
    fields = {"evaluation_id": evaluation.id, "job_id": evaluation.job_id}
    estimate = evaluation.cost_usd
    evaluation.cost_usd = actual_cost(message.usage, config.llm.prices)
    logger.info(
        "Collected evaluation",
        extra=fields
        | {
            "stop_reason": message.stop_reason,
            "input_tokens": message.usage.input_tokens,
            "cache_write_tokens": message.usage.cache_creation_input_tokens,
            "cache_read_tokens": message.usage.cache_read_input_tokens,
            "output_tokens": message.usage.output_tokens,
            "estimated_cost_usd": estimate,
            "cost_usd": evaluation.cost_usd,
        },
    )
    if message.stop_reason == "refusal":
        evaluation.status = "refused"
        return
    try:
        # Empty when there is no text; cut short when the tokens ran out. Neither is valid.
        text = next((block.text for block in message.content if block.type == "text"), "")
        verdict = Verdict.model_validate_json(text)
    except ValidationError as e:
        evaluation.status = "failed"
        logger.warning("Verdict invalid", extra=fields | {"problems": field_paths(e)})
        return

    job = evaluation.job
    # Otherwise the text that was judged is gone, and the verdict no longer describes the job.
    if job.content_hash == evaluation.job_content_hash:
        verdict, invented = drop_unquoted_violations(verdict, posting_text(job))
        if invented:
            logger.warning(
                "Violations without a real quote ignored", extra=fields | {"constraints": invented}
            )
        job.attributes = add_attributes(job.attributes, verdict.attributes)
    evaluation.status = "succeeded"
    evaluation.verdict = verdict.model_dump(mode="json", exclude_none=True)
    evaluation.score, evaluation.is_match = score_verdict(verdict, config.scoring)
    evaluation.scoring_version = config.scoring.version


def collect_batches() -> int:
    """Store the results of every batch that has ended"""
    with SessionLocal() as session:
        batch_ids = session.scalars(
            select(Evaluation.provider_batch_id).where(Evaluation.status == "pending").distinct()
        ).all()

    # Downloaded before the jobs are locked, so an ingest never waits on the API.
    ended_ids = []
    results = {}
    for batch_id in batch_ids:
        assert batch_id  # set before a pending row is committed
        batch = anthropic_client.messages.batches.retrieve(batch_id)
        if batch.processing_status != "ended":
            continue
        ended_ids.append(batch_id)
        # Results are deleted after 29 days; what is missing here is submitted again.
        if not batch.archived_at:
            for response in anthropic_client.messages.batches.results(batch_id):
                results[response.custom_id] = response.result
        logger.info("Batch ended", extra={"batch_id": batch_id, "ended_at": str(batch.ended_at)})
    if not ended_ids:
        return 0

    with SessionLocal() as session:
        # Locks the jobs, so an ingest can't change one between the check and the write.
        evaluations = session.scalars(
            select(Evaluation)
            .join(Evaluation.job)
            .options(contains_eager(Evaluation.job))
            .where(Evaluation.provider_batch_id.in_(ended_ids), Evaluation.status == "pending")
            .order_by(Job.id)
            .with_for_update()
        ).all()
        for evaluation in evaluations:
            result = results.get(str(evaluation.id))
            evaluation.completed_at = datetime.now(UTC)
            if result and result.type == "succeeded":
                store_message(evaluation, result.message)
                continue
            error = result.error.error.type if result and result.type == "errored" else None
            final = (
                error == "invalid_request_error" or evaluation.attempts >= config.llm.max_attempts
            )
            evaluation.status = "failed" if final else "expired"
            evaluation.cost_usd = 0  # not billed
            logger.warning(
                "Evaluation not completed",
                extra={
                    "evaluation_id": evaluation.id,
                    "job_id": evaluation.job_id,
                    "result": result.type if result else "missing",
                    "error": error,
                    "attempts": evaluation.attempts,
                    "status": evaluation.status,
                },
            )
        session.commit()
    return len(evaluations)


def rescore() -> int:
    """Score the stored verdicts again if the scoring config changed, without the model"""
    with SessionLocal() as session:
        evaluations = session.scalars(
            select(Evaluation).where(
                Evaluation.status == "succeeded",
                Evaluation.scoring_version != config.scoring.version,
            )
        ).all()
        for evaluation in evaluations:
            verdict = Verdict.model_validate(evaluation.verdict)
            evaluation.score, evaluation.is_match = score_verdict(verdict, config.scoring)
            evaluation.scoring_version = config.scoring.version
        session.commit()
    return len(evaluations)


def submit_batch(profile: Profile) -> int:
    """Send the eligible candidates that fit the budget as one batch"""
    llm = config.llm
    params: Any = request_params(profile, llm)  # a plain dict, not the SDK's TypedDict
    prompt_version, prompt = serialize_params(params)
    with SessionLocal() as session:
        # Pending evaluations count at their estimate.
        spent = float(
            session.scalar(
                select(func.sum(Evaluation.cost_usd)).where(
                    Evaluation.submitted_at >= func.date_trunc("month", func.now(), config.timezone)
                )
            )
            or 0
        )

        updated_at = func.coalesce(Job.ats_updated_at, Job.first_seen_at)
        judged = and_(
            Evaluation.job_id == Job.id,
            Evaluation.job_content_hash == Job.content_hash,
            Evaluation.status != "expired",
        )
        judged_by_this_key = and_(
            judged, Evaluation.prompt_version == prompt_version, Evaluation.model == llm.model
        )
        eligible = (
            select(Job, Company.name)
            .join(Company, Company.id == Job.company_id)
            .where(
                Company.enabled,
                Job.last_seen_at == Company.last_fetch_at,  # open
                Job.screening["outcome"].astext == "candidate",
                ~exists().where(judged_by_this_key),
                or_(
                    ~exists().where(judged),
                    Job.first_seen_at >= func.now() - timedelta(days=llm.reevaluation_window_days),
                ),
            )
            .order_by(updated_at.desc(), Job.id.desc())
        )
        in_backlog_window = updated_at >= func.now() - timedelta(days=llm.backlog_window_days)

        candidates: list[Row[Job, str]] = []
        for query, is_backlog, cap in (
            (eligible, False, llm.daily_cap),
            (eligible.where(in_backlog_window), True, llm.backlog_cap),
        ):
            submitted_today = session.scalar(
                select(func.count())
                .select_from(Evaluation)
                .join(Evaluation.job)
                .where(
                    Evaluation.submitted_at >= func.date_trunc("day", func.now(), config.timezone),
                    Job.is_backlog == is_backlog,
                )
            )
            candidates += session.execute(
                query.where(Job.is_backlog == is_backlog).limit(
                    max(cap - (submitted_today or 0), 0)
                )
            ).all()

        affordable: list[tuple[Job, str, float]] = []
        for job, company in candidates:
            message = job_message(job, company)
            cost = estimate_cost(len(prompt), message, llm.prices)
            if spent + cost > llm.monthly_budget_usd:
                break
            spent += cost
            affordable.append((job, message, cost))
        if len(affordable) < len(candidates):
            logger.warning(
                "Monthly budget reached",
                extra={
                    "held_back": len(candidates) - len(affordable),
                    "month_to_date_usd": round(spent, 4),
                },
            )
        if not affordable:
            return 0

        # Stored first, so no evaluation can point to a prompt that can't be looked up.
        s3_client.put_object(
            Bucket=settings.aws.bucket, Key=f"prompts/{prompt_version}.json", Body=prompt
        )

        retries = {
            (evaluation.job_id, evaluation.job_content_hash): evaluation
            for evaluation in session.scalars(
                select(Evaluation).where(
                    Evaluation.status == "expired",
                    Evaluation.prompt_version == prompt_version,
                    Evaluation.model == llm.model,
                )
            )
        }
        submitted = []
        for job, message, cost in affordable:
            evaluation = retries.get((job.id, job.content_hash))
            if evaluation is None:
                evaluation = Evaluation(
                    job_id=job.id,
                    job_content_hash=job.content_hash,
                    prompt_version=prompt_version,
                    model=llm.model,
                    attempts=0,
                )
                session.add(evaluation)
            evaluation.status = "pending"
            evaluation.attempts += 1
            evaluation.cost_usd = cost
            evaluation.submitted_at = datetime.now(UTC)
            evaluation.completed_at = None
            submitted.append((evaluation, message))
        session.flush()  # assigns the ids

        # If this fails, nothing is committed and the candidates stay eligible.
        batch = anthropic_client.messages.batches.create(
            requests=[
                {
                    "custom_id": str(evaluation.id),
                    "params": params
                    | {"model": llm.model, "messages": [{"role": "user", "content": message}]},
                }
                for evaluation, message in submitted
            ]
        )
        for evaluation, _ in submitted:
            evaluation.provider_batch_id = batch.id
        session.commit()

    logger.info(
        "Submitted batch",
        extra={
            "batch_id": batch.id,
            "prompt_version": prompt_version,
            "requests": len(submitted),
            "estimated_cost_usd": round(sum(cost for _, _, cost in affordable), 4),
            "month_to_date_usd": round(spent, 4),
        },
    )
    return len(submitted)


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    try:
        # Held until this session closes. The work below uses its own short transactions.
        with SessionLocal() as lock_session:
            if not lock_session.scalar(select(func.pg_try_advisory_xact_lock(LOCK_ID))):
                logger.info("Another evaluate is running")
                return {"statusCode": 200, "message": "Already running"}
            collected = collect_batches()
            rescored = rescore()
            profile = load_profile()
            submitted = submit_batch(profile) if profile else 0
    except Exception as e:
        logger.error("Error evaluating jobs", extra={"error": type(e).__name__})
        raise

    logger.info(
        "Evaluated jobs",
        extra={"collected": collected, "rescored": rescored, "submitted": submitted},
    )
    return {"statusCode": 200, "message": f"Collected {collected}, submitted {submitted}"}
