"""L4-OSP-010: OpenSpec's warning about a long requirement does not fail a strict validation, and nothing else is
waived. The replies are recorded from OpenSpec 2.4.2 (`scripts/dev/record_openspec.py`)."""

import json
from pathlib import Path

import pytest

from l4.doctor.context import CmdResult
from l4.specs.base import Framework, UnitRef, ValidationReport
from l4.specs.openspec import OpenSpecCli, OpenSpecProvider

RECORDED = Path(__file__).resolve().parents[2] / "fixtures" / "recorded" / "openspec" / "2.4.2"
LONG = (
    "Requirement text is very long (>500 characters). Move examples and edge cases into scenarios, "
    "or split it into separate requirements that each state one behavior."
)


def reply_of(case: str) -> dict:
    return json.loads((RECORDED / f"{case}.json").read_text(encoding="utf-8"))


def judge(tmp_path: Path, env, reply: dict, *, strict: bool = True) -> ValidationReport:
    repo = tmp_path / "repo"
    repo.mkdir(exist_ok=True)
    text = json.dumps(reply).replace("{{REPO}}", str(repo))
    cli = OpenSpecCli(repo, env, runner=lambda *a: CmdResult(1, text, ""))
    name = reply["items"][0]["id"]
    return OpenSpecProvider(repo, env, cli=cli).validate(UnitRef(Framework.OPENSPEC, name, repo), strict=strict)


def reply_with(*issues: tuple[str, str]) -> dict:
    """The reply for one change that the CLI calls invalid, with these (level, message) issues."""
    reply = reply_of("validate-long-delta-strict")
    reply["items"][0]["issues"] = [{"level": level, "path": "greeting/spec.md", "message": m} for level, m in issues]
    return reply


@pytest.mark.parametrize(
    ("case", "count"), [("validate-long-delta-strict", 2), ("validate-long-spec-strict", 1)], ids=["delta", "main"]
)
def test_scn_det_16_only_the_length_warning(tmp_path: Path, fake_install, case, count):
    reply = reply_of(case)
    said = [i["message"] for i in reply["items"][0]["issues"]]
    assert reply["items"][0]["valid"] is False and len(said) == count
    report = judge(tmp_path, fake_install, reply)
    assert report.valid
    assert [(i.level, i.message) for i in report.issues] == [("INFO", m) for m in said]


def test_scn_det_16_any_limit_and_a_name_with_a_quote_and_a_line_break(tmp_path: Path, fake_install):
    message = 'ADDED "say \\"hi\\"\u2028twice": ' + LONG.replace(">500", ">1200")
    assert judge(tmp_path, fake_install, reply_with(("WARNING", message))).valid


def test_scn_det_17_another_warning_beside_it(tmp_path: Path, fake_install):
    report = judge(tmp_path, fake_install, reply_of("validate-long-no-then-strict"))
    assert not report.valid
    assert [i.level for i in report.issues] == ["INFO", "WARNING"]
    assert "is missing a THEN step" in report.issues[1].message


def test_scn_det_17_an_error_beside_it(tmp_path: Path, fake_install):
    report = judge(tmp_path, fake_install, reply_with(("WARNING", LONG), ("ERROR", "broken")))
    assert not report.valid and [i.level for i in report.issues] == ["INFO", "ERROR"]


def test_scn_det_18_a_requirement_name_that_quotes_the_warning(tmp_path: Path, fake_install):
    reply = reply_of("validate-long-name-strict")
    assert LONG in reply["items"][0]["issues"][0]["message"]
    report = judge(tmp_path, fake_install, reply)
    assert not report.valid and [i.level for i in report.issues] == ["WARNING"]


@pytest.mark.parametrize(
    "message",
    [
        LONG.replace("one behavior.", "one behaviour."),
        LONG + " ",
        'REMOVED "Old": ' + LONG,
        "Task 1: " + LONG,
    ],
    ids=["changed-sentence", "trailing-text", "another-operation", "another-prefix"],
)
def test_scn_det_17_a_sentence_that_is_not_exactly_the_length_warning_still_fails(
    tmp_path: Path, fake_install, message
):
    report = judge(tmp_path, fake_install, reply_with(("WARNING", message)))
    assert not report.valid and report.issues[0].level == "WARNING"


def test_scn_det_17_an_invalid_reply_without_issues_stays_invalid(tmp_path: Path, fake_install):
    assert not judge(tmp_path, fake_install, reply_with()).valid
    assert not judge(tmp_path, fake_install, reply_with(("INFO", "a note"))).valid


def test_scn_det_16_without_strict_nothing_changes(tmp_path: Path, fake_install):
    reply = reply_of("validate-long-delta-nonstrict")
    assert reply["items"][0]["valid"] is True
    report = judge(tmp_path, fake_install, reply, strict=False)
    assert report.valid and [i.level for i in report.issues] == ["WARNING", "WARNING"]
