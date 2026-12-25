import json
import logging
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from shared.integrations.ats import ATS_CLIENTS
from shared.integrations.ats.base import Posting
from shared.integrations.ats.greenhouse import Greenhouse
from shared.integrations.ats.http_client import FetchFailed, TemporaryFailure
from shared.models import Company, Job
from shared.schemas.screening import ScreeningRules
from shared.screening import screen, title_rule
from shared.utils.session import SessionLocal

# Lambda formats log records as JSON (log_format = "JSON" in infra/<service>/lambda.tf)
logger = logging.getLogger()
logger.setLevel("INFO")


def screen_job(job: Job, company: Company, rules: ScreeningRules) -> None:
    """Set the job's screening, first fetching the pay that Greenhouse leaves out of its list"""
    ats_client = ATS_CLIENTS[job.ats]
    previous = job.screening["rules"] if job.screening else []
    if (
        isinstance(ats_client, Greenhouse)
        and title_rule(job.title_norm, rules.title).outcome == "pass"
        # Otherwise it was fetched when this content first passed.
        and not any(r["rule"] == "title" and r["outcome"] == "pass" for r in previous)
    ):
        try:
            salary = ats_client.fetch_pay(company.board_token, job.ats_job_id)
        except TemporaryFailure:
            raise
        except FetchFailed as e:
            # Most likely just taken down. Left unscreened, so the next run tries again.
            job.screening = None
            logger.warning(
                "Failed to fetch pay, job left unscreened",
                extra={
                    "ats_job_id": job.ats_job_id,
                    "reason": e.reason,
                    "http_status": e.http_status,
                },
            )
            return
        if salary:
            job.attributes = job.attributes | {"salary": salary.model_dump(exclude_none=True)}

    result = screen(company.slug, job.title_norm, job.locations, job.attributes, rules)
    job.screening = result.model_dump(mode="json")


def store_jobs(
    message: dict[str, Any], postings: list[Posting], fetched_at: datetime
) -> dict[str, int] | None:
    """Upsert and screen the board's postings; None if the fetch is out of date, else the counts"""
    criteria = message["screening_criteria"]
    rules = ScreeningRules.model_validate(criteria) if criteria else None
    ruleset_version = rules.version if rules else None
    with SessionLocal() as session:
        # The lock makes a redelivered message for the same company wait its turn.
        company = session.scalars(
            select(Company)
            .where(Company.id == message["company_id"])
            .options(selectinload(Company.jobs))
            .with_for_update()
        ).one()
        previous_fetch_at = company.last_fetch_at
        if (company.ats, company.board_token) != (message["ats"], message["board_token"]) or (
            previous_fetch_at is not None and previous_fetch_at >= fetched_at
        ):
            return None

        jobs = {job.ats_job_id: job for job in company.jobs if job.ats == company.ats}
        open_ids = {
            job.ats_job_id for job in jobs.values() if job.last_seen_at == previous_fetch_at
        }
        new = changed = screened = candidates = 0

        for posting in postings:
            job = jobs.get(posting["ats_job_id"])
            if job is None:
                job = Job(
                    ats=company.ats,
                    first_seen_at=fetched_at,
                    is_backlog=previous_fetch_at is None,
                    **posting,
                )
                jobs[job.ats_job_id] = job
                company.jobs.append(job)
                new += 1
            elif job.content_hash != posting["content_hash"]:
                for column, value in posting.items():
                    setattr(job, column, value)
                # It described the old content. Without rules in this run, the next one screens it.
                job.screening = None
                changed += 1
            # These can change without the content changing.
            job.url = posting["url"]
            job.ats_updated_at = posting["ats_updated_at"]
            job.last_seen_at = fetched_at

            if rules and (job.screening or {}).get("ruleset_version") != ruleset_version:
                screen_job(job, company, rules)
                if job.screening:
                    screened += 1
                    candidates += job.screening["outcome"] == "candidate"

        company.last_fetch_at = fetched_at
        session.commit()

    seen_ids = {posting["ats_job_id"] for posting in postings}
    return {
        "seen": len(seen_ids),
        "new": new,
        "changed": changed,
        "closed": len(open_ids - seen_ids),
        "screened": screened,
        "candidates": candidates,
    }


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    try:
        # One message per invocation (batch_size = 1 in infra/ingest/lambda.tf)
        [record] = event["Records"]
        message = json.loads(record["body"])
        fields = {"company_id": message["company_id"], "ats": message["ats"]}
        fetched_at = datetime.now(UTC)
        postings = ATS_CLIENTS[message["ats"]].fetch_jobs(message["board_token"])
        counts = store_jobs(message, postings, fetched_at)
    except FetchFailed as e:
        # Already retried. Nothing is stored, so the company's jobs stay as they were.
        logger.error(
            "Failed to fetch board",
            extra=fields | {"reason": e.reason, "http_status": e.http_status},
        )
        return {"statusCode": 502, "message": f"Fetch failed: {e.reason}"}
    except Exception as e:
        logger.error("Error ingesting company", extra=fields | {"error": type(e).__name__})
        raise

    if counts is None:
        logger.warning("Skipped out-of-date fetch", extra=fields)
        return {"statusCode": 200, "message": "Out-of-date fetch"}

    logger.info("Ingested company", extra=fields | counts)
    return {"statusCode": 200, "message": f"Ingested {counts['seen']} jobs"}
