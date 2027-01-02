"""Edit one private YAML input in S3: download, edit, validate, upload, delete the local copy."""

import os
import shlex
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import boto3
import typer
from botocore.exceptions import BotoCoreError, ClientError
from pydantic import BaseModel

from ingest.screening import failed_checks
from shared.schemas.screening import ScreeningRules
from shared.settings.base import settings
from shared.utils.yaml_input import InvalidInput, parse_yaml

s3_client = boto3.client("s3", region_name=settings.aws.region)


def download(key: str) -> bytes | None:
    """The current object, or None when it does not exist yet"""
    try:
        return s3_client.get_object(Bucket=settings.aws.bucket, Key=key)["Body"].read()
    except ClientError as e:
        error = e.response["Error"]
        # Without s3:ListBucket, S3 reports a missing key as AccessDenied naming that action.
        # A denied read names s3:GetObject instead.
        if error["Code"] == "NoSuchKey" or (
            error["Code"] == "AccessDenied" and "s3:ListBucket" in error.get("Message", "")
        ):
            return None
        raise


def upload(key: str, body: bytes, create: bool) -> None:
    """Upload, offering to retry so a failed request does not lose the edit"""
    # When creating, S3 refuses the write if the object turns out to exist.
    condition = {"IfNoneMatch": "*"} if create else {}
    while True:
        try:
            s3_client.put_object(Bucket=settings.aws.bucket, Key=key, Body=body, **condition)
            return
        except (BotoCoreError, ClientError) as e:
            typer.echo(f"Upload failed: {e}", err=True)
            typer.confirm("Try again?", default=True, abort=True)


def edit_s3_yaml(key: str, model: type[BaseModel], example: Path) -> None:
    """Edit the object at ``key`` in $EDITOR and upload it only once it is valid"""
    current = download(key)
    if current is None:
        typer.echo(f"{key} does not exist yet, starting from {example.name}")
    original = example.read_bytes() if current is None else current
    editor = shlex.split(os.environ.get("EDITOR") or "vi")

    # A private directory, so editor swap and backup files are deleted with the copy.
    with TemporaryDirectory() as directory:
        path = Path(directory) / Path(key).name
        path.write_bytes(original)
        while True:
            if subprocess.run([*editor, str(path)]).returncode != 0:
                typer.echo("The editor exited with an error, nothing uploaded", err=True)
                raise typer.Abort()
            edited = path.read_bytes()
            if edited == original:
                typer.echo("No changes, nothing uploaded")
                return
            try:
                parsed = parse_yaml(model, edited)
                if isinstance(parsed, ScreeningRules) and (problems := failed_checks(parsed)):
                    raise InvalidInput(problems)
                break
            except InvalidInput as e:
                typer.echo(f"{key} is invalid:", err=True)
                for problem in e.problems:
                    typer.echo(f"  {problem}", err=True)
                typer.confirm("Re-open the file?", default=True, abort=True)
        upload(key, edited, create=current is None)
    typer.echo(f"Uploaded s3://{settings.aws.bucket}/{key}")
