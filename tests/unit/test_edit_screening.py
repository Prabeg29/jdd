"""scripts/cli.py edit commands with a fake S3 client and a scripted $EDITOR."""

import io
import sys
from pathlib import Path
from typing import Any

import pytest
from botocore.exceptions import ClientError
from typer.testing import CliRunner

import cli
import edit_s3_yaml
from shared.settings.pipeline import pipeline_config

KEY = pipeline_config().inputs.screening_key
CURRENT = b"title: {allow: [software engineer]}\n"
VALID = "title: {allow: [platform engineer]}\n"
INVALID = "title: {allow: [platform engineer], surprise: 1}\n"


class FakeS3:
    def __init__(self) -> None:
        self.body: bytes | None = CURRENT
        self.error = {"Code": "NoSuchKey", "Message": "The specified key does not exist."}
        self.put_failures = 0
        self.puts: list[tuple[str, bytes]] = []
        self.conditions: list[str | None] = []

    def get_object(self, Bucket: str, Key: str) -> dict[str, Any]:  # noqa: N803
        if self.body is None:
            raise ClientError({"Error": self.error}, "GetObject")
        return {"Body": io.BytesIO(self.body)}

    def put_object(
        self,
        Bucket: str,  # noqa: N803
        Key: str,  # noqa: N803
        Body: bytes,  # noqa: N803
        IfNoneMatch: str | None = None,  # noqa: N803
    ) -> None:
        if self.put_failures:
            self.put_failures -= 1
            raise ClientError({"Error": {"Code": "ExpiredToken"}}, "PutObject")
        self.puts.append((Key, Body))
        self.conditions.append(IfNoneMatch)


class Editor:
    """Each run of $EDITOR logs the path and text it was given, then writes the next save."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.dir = tmp_path
        script = tmp_path / "editor.py"
        script.write_text(
            "import sys, pathlib\n"
            "here, target = pathlib.Path(__file__).parent, pathlib.Path(sys.argv[1])\n"
            "(here / 'path').write_text(str(target))\n"
            "(here / 'seen').write_bytes(target.read_bytes())\n"
            "saves = sorted(here.glob('save-*'))\n"
            "if not saves: sys.exit(1)\n"
            "target.write_bytes(saves[0].read_bytes())\n"
            "saves[0].unlink()\n"
        )
        monkeypatch.setenv("EDITOR", f"{sys.executable} {script}")

    def will_save(self, *texts: str) -> None:
        for i, text in enumerate(texts):
            (self.dir / f"save-{i}").write_text(text)

    @property
    def seen(self) -> bytes:
        return (self.dir / "seen").read_bytes()

    def assert_no_local_copy(self) -> None:
        assert not Path((self.dir / "path").read_text()).parent.exists()


@pytest.fixture
def s3(monkeypatch: pytest.MonkeyPatch) -> FakeS3:
    fake = FakeS3()
    monkeypatch.setattr(edit_s3_yaml, "s3_client", fake)
    return fake


@pytest.fixture
def editor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Editor:
    return Editor(tmp_path, monkeypatch)


def run(answers: str = "", name: str = "screening") -> Any:
    return CliRunner().invoke(cli.app, ["edit", name], input=answers)


def test_valid_edit_uploads_once(s3: FakeS3, editor: Editor) -> None:
    editor.will_save(VALID)
    assert run().exit_code == 0
    assert editor.seen == CURRENT
    assert s3.puts == [(KEY, VALID.encode())]
    assert s3.conditions == [None]
    editor.assert_no_local_copy()


def test_invalid_edit_then_abort_uploads_nothing(s3: FakeS3, editor: Editor) -> None:
    editor.will_save(INVALID)
    result = run("n\n")
    assert result.exit_code == 1
    assert "title.surprise: extra_forbidden" in result.output
    assert s3.puts == []
    editor.assert_no_local_copy()


def test_failing_check_blocks_the_upload(s3: FakeS3, editor: Editor) -> None:
    checks = "checks: {pass: [Platform Engineer], fail: [ML Platform Engineer]}\n"
    fixed = VALID.replace("]}", "], avoid: [ml]}") + checks
    editor.will_save(VALID + checks, fixed)
    result = run("y\n")
    assert result.exit_code == 0
    assert "checks.fail: 'ML Platform Engineer' does not fail" in result.output
    assert s3.puts == [(KEY, fixed.encode())]


def test_invalid_edit_can_be_reopened_and_fixed(s3: FakeS3, editor: Editor) -> None:
    editor.will_save(INVALID, VALID)
    assert run("y\n").exit_code == 0
    assert editor.seen == INVALID.encode()
    assert s3.puts == [(KEY, VALID.encode())]


def test_unchanged_file_is_not_uploaded(s3: FakeS3, editor: Editor) -> None:
    editor.will_save(CURRENT.decode())
    assert run().exit_code == 0
    assert s3.puts == []
    editor.assert_no_local_copy()


def test_failing_editor_uploads_nothing(s3: FakeS3, editor: Editor) -> None:
    assert run().exit_code == 1
    assert s3.puts == []
    editor.assert_no_local_copy()


@pytest.mark.parametrize(
    "error",
    [
        {"Code": "NoSuchKey", "Message": "The specified key does not exist."},
        {"Code": "AccessDenied", "Message": "not authorized to perform: s3:ListBucket on x"},
    ],
    ids=["no-such-key", "no-list-permission"],
)
def test_missing_object_is_created_from_the_example(
    s3: FakeS3, editor: Editor, error: dict[str, str]
) -> None:
    s3.body, s3.error = None, error
    editor.will_save(VALID)
    assert run().exit_code == 0
    assert editor.seen == (cli.EXAMPLES / "screening.example.yml").read_bytes()
    assert s3.puts == [(KEY, VALID.encode())]
    assert s3.conditions == ["*"]


def test_other_download_errors_do_not_start_from_the_example(s3: FakeS3, editor: Editor) -> None:
    s3.body = None
    s3.error = {"Code": "AccessDenied", "Message": "not authorized to perform: s3:GetObject on x"}
    assert isinstance(run().exception, ClientError)
    assert s3.puts == []


def test_failed_upload_can_be_retried(s3: FakeS3, editor: Editor) -> None:
    s3.put_failures = 1
    editor.will_save(VALID)
    assert run("y\n").exit_code == 0
    assert s3.puts == [(KEY, VALID.encode())]
    editor.assert_no_local_copy()


def test_exception_deletes_the_local_copy(
    s3: FakeS3, editor: Editor, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(edit_s3_yaml, "upload", boom)
    editor.will_save(VALID)
    assert isinstance(run().exception, RuntimeError)
    editor.assert_no_local_copy()


def test_edit_companies_rejects_then_uploads_the_company_list(s3: FakeS3, editor: Editor) -> None:
    valid = "companies: [{name: Acme, ats: lever, board: acme}]\n"
    s3.body = None
    editor.will_save(valid.replace("lever", "workday"), valid)
    result = run("y\n", name="companies")
    assert result.exit_code == 0
    assert "companies.0.ats: literal_error" in result.output
    assert s3.puts == [(pipeline_config().inputs.companies_key, valid.encode())]
    editor.assert_no_local_copy()
