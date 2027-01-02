import json
import logging
from itertools import batched
from typing import Any

import boto3
from botocore.exceptions import ClientError
from sqlalchemy import select

from shared.models import Company
from shared.schemas.companies import CompanyList
from shared.schemas.profile import Profile
from shared.schemas.screening import ScreeningRules
from shared.settings.base import settings
from shared.settings.pipeline import pipeline_config
from shared.utils.session import SessionLocal
from shared.utils.yaml_input import InvalidInput, parse_yaml

s3_client = boto3.client("s3", region_name=settings.aws.region)
sqs_client = boto3.client("sqs", region_name=settings.aws.region)

# Lambda formats log records as JSON (log_format = "JSON" in infra/<service>/lambda.tf)
logger = logging.getLogger()
logger.setLevel("INFO")

# SQS accepts at most 10 messages per send_message_batch call
BATCH_SIZE = 10
COMPANIES_KEY = pipeline_config().inputs.companies_key
SCREENING_KEY = pipeline_config().inputs.screening_key
PROFILE_KEY = pipeline_config().inputs.profile_key


def sync_companies() -> None:
    """Match the companies table to the list in S3, or keep the last sync if that is unusable"""
    try:
        response = s3_client.get_object(Bucket=settings.aws.bucket, Key=COMPANIES_KEY)
        entries = parse_yaml(CompanyList, response["Body"].read()).companies
    except (ClientError, InvalidInput) as e:
        logger.warning(
            "Failed to load companies, using the last sync",
            extra={"error": type(e).__name__, "detail": str(e)},
        )
        return

    with SessionLocal() as session:
        companies = {company.slug: company for company in session.scalars(select(Company))}

        # (ats, board_token) is unique, so first free each board that moves to another company.
        owners: dict[tuple[str, str], str] = {
            (entry.ats, entry.board): entry.slug for entry in entries
        }
        for holder in companies.values():
            if owners.get((holder.ats, holder.board_token), holder.slug) != holder.slug:
                holder.board_token = f"{holder.board_token}#moved-{holder.id}"
        session.flush()

        for entry in entries:
            company = companies.pop(entry.slug, None)
            if company is None:
                company = Company(slug=entry.slug)
                session.add(company)
            if (company.ats, company.board_token) != (entry.ats, entry.board):
                # The new board's first fetch is backlog, not a flood of new matches.
                company.last_fetch_at = None
            company.name = entry.name
            company.ats = entry.ats
            company.board_token = entry.board
            company.enabled = entry.enabled

        # Whatever is left was removed from the list: disable it, keep its history.
        for company in companies.values():
            company.enabled = False
        session.commit()


def load_screening_criteria() -> dict[str, Any] | None:
    """Read the screening rules from S3, or None if they are unusable"""
    try:
        response = s3_client.get_object(Bucket=settings.aws.bucket, Key=SCREENING_KEY)
        rules = parse_yaml(ScreeningRules, response["Body"].read())
    except (ClientError, InvalidInput) as e:
        logger.warning(
            "Failed to load screening criteria, jobs will be stored unscreened",
            extra={"error": type(e).__name__, "detail": str(e)},
        )
        return None

    logger.info(
        "Loaded screening criteria",
        extra={"ruleset_version": rules.version, "s3_version_id": response.get("VersionId")},
    )
    return rules.model_dump(mode="json")


def check_profile() -> None:
    """Log a missing or invalid profile now, before evaluate needs it"""
    try:
        response = s3_client.get_object(Bucket=settings.aws.bucket, Key=PROFILE_KEY)
        parse_yaml(Profile, response["Body"].read())
    except (ClientError, InvalidInput) as e:
        logger.warning(
            "Failed to load profile, jobs will not be evaluated",
            extra={"error": type(e).__name__, "detail": str(e)},
        )


def send_companies_to_sqs(queue_url: str, screening_criteria: dict[str, Any] | None) -> int:
    """Push one SQS message per enabled company"""
    with SessionLocal() as session:
        companies = session.scalars(select(Company).where(Company.enabled).order_by(Company.id))
        entries = [
            {
                "Id": str(company.id),
                "MessageBody": json.dumps(
                    {
                        "company_id": company.id,
                        "ats": company.ats,
                        "board_token": company.board_token,
                        "screening_criteria": screening_criteria,
                    }
                ),
            }
            for company in companies
        ]

    for chunk in batched(entries, BATCH_SIZE, strict=False):
        response = sqs_client.send_message_batch(QueueUrl=queue_url, Entries=list(chunk))
        if response.get("Failed"):
            raise RuntimeError(f"{len(response['Failed'])} SQS messages failed to send")

    return len(entries)


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    try:
        queue_url = settings.aws.ingest_queue_url
        if queue_url is None:
            raise RuntimeError("AWS__INGEST_QUEUE_URL is not set")
        sync_companies()
        check_profile()
        sent = send_companies_to_sqs(queue_url, load_screening_criteria())
    except Exception as e:
        logger.error("Error dispatching companies", extra={"error": type(e).__name__})
        raise

    logger.info("Dispatched companies", extra={"companies": sent})
    return {"statusCode": 200, "message": f"Dispatched {sent} companies"}
