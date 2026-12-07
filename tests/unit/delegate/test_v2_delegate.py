"""A delegate runs on its profile's own pinned OpenCode major (L4-DLG-016, D6 of `delegate-opencode-v2`; SCN-DLG-158):
the `binary` probe step is the one rule, so a binary of the other major makes the profile unusable and the question
escalates, never defers. The probe results here are the real `_binary` ones, not scripted texts."""

import json
from pathlib import Path

import pytest

from l4.agents.base import ProbeCtx
from l4.agents.opencode import probe_opencode
from l4.agents.opencode_v2 import probe_opencode_v2
from l4.config.schema import Profile
from l4.delegate import run as pass_module
from l4.doctor.context import CmdResult

from ..agents.cli_streams import oc_finish, oc_text, oc_tool
from ..availability.conftest import FakeRun
from .cli_adapters import OPENCODE_PROFILE, OPENCODE_V2_PROFILE, ScriptedOpenCode, ScriptedOpenCodeV2
from .conftest import blocked
from .test_pass import results, status_of
from .test_pass_adapters import text_of

V1_BINARY = {("--version",): CmdResult(0, "opencode 1.18.34\n", "")}
V2_BINARY = {("--version",): CmdResult(0, "opencode v2.2.6\n", "")}
MODEL = "opencode-go/deepseek-v4.1-flash"


def v1_profile() -> Profile:
    return Profile(adapter="opencode", model=MODEL, vendor="deepseek")


def v2_profile() -> Profile:
    return Profile(adapter="opencode", model=MODEL, vendor="deepseek", options={"cli_major": 2})


def ctx_with(tmp_path: Path, rules, binary: str) -> ProbeCtx:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    (bin_dir / binary).write_text("#!/bin/sh\n")
    (bin_dir / binary).chmod(0o755)
    scratch = tmp_path / "scratch"
    scratch.mkdir(exist_ok=True)
    return ProbeCtx(environ={"PATH": str(bin_dir), "HOME": str(tmp_path / "h")}, cwd=scratch, run=FakeRun(rules))


# -- SCN-DLG-158: the probe -----------------------------------------------------------------------------


def test_scn_dlg_158_a_v2_profile_on_a_binary_that_reports_v1_fails_binary(tmp_path):
    out = probe_opencode_v2(v2_profile(), "binary", ctx_with(tmp_path, V1_BINARY, "opencode2"))
    assert not out.ok and out.step == "binary"
    assert (out.reason or "").startswith("opencode2 1.18.34 is OpenCode v1; this profile runs v2")
    assert "options.cli_major: 2" in out.reason and "@opencode/cli" in out.reason


def test_scn_dlg_158_a_v1_profile_on_a_binary_that_reports_v2_fails_binary(tmp_path):
    out = probe_opencode(v1_profile(), "binary", ctx_with(tmp_path, V2_BINARY, "opencode"))
    assert not out.ok and out.step == "binary"
    assert (out.reason or "").startswith("opencode 2.2.6 is OpenCode v2; this profile runs v1")


@pytest.mark.parametrize(
    ("profile", "probe", "rules", "binary", "major"),
    [
        (v1_profile(), probe_opencode, V1_BINARY, "opencode", 1),
        (v2_profile(), probe_opencode_v2, V2_BINARY, "opencode2", 2),
    ],
)
def test_each_profile_passes_binary_on_its_own_major(tmp_path, profile, probe, rules, binary, major):
    out = probe(profile, "binary", ctx_with(tmp_path, rules, binary))
    assert out.ok and out.detail["major"] == major


# -- SCN-DLG-158: the pass ----------------------------------------------------------------------------------


class RealBinaryProbe(ScriptedOpenCode):
    """The scripted opencode adapter whose probe is the real one, over a version the test sets."""

    def __init__(self, ctx: ProbeCtx) -> None:
        super().__init__([])
        self._ctx = ctx

    def probe(self, profile, step, ctx):
        return probe_opencode(profile, step, self._ctx)


def test_scn_dlg_158_a_v1_delegate_on_a_v2_binary_escalates_and_does_not_defer(delegate_run, install_cli, tmp_path):
    adapter = install_cli("opencode", RealBinaryProbe(ctx_with(tmp_path, V2_BINARY, "opencode")))
    run = delegate_run([blocked("technical")], profiles={"dlg": OPENCODE_PROFILE})
    assert adapter.requests == []  # no call was made
    (result,) = results(run)
    assert result["status"] == "escalated" and result["reason"].startswith("no delegate profile is usable:")
    assert "opencode 2.2.6 is OpenCode v2; this profile runs v1" in result["reason"]
    assert not [e for e in results(run) if e["status"] == "deferred"] and run.code == 11


# -- the pass, with a v2 profile in roles.delegate (needs the load check of L4-OCV-014 gone) ------------------------

CANARY = "ENVCANARY-4f2a9c"
RATE_LIMITED = json.dumps(
    {
        "type": "error",
        "sessionID": "ses_1",
        "error": {"name": "APIError", "data": {"message": "slow down", "statusCode": 429}},
    }
)


@pytest.fixture
def committed_env(tdd_repo, raw):
    """A committed `.env` and `config/.env.local` with a canary, and a nested instruction file."""
    for path in (".env", "config/.env.local", "docs/AGENTS.md"):
        (tdd_repo.repo / path).parent.mkdir(parents=True, exist_ok=True)
        (tdd_repo.repo / path).write_text(f"{CANARY}\n")
    raw(tdd_repo.repo, "add", "-f", ".env", "config/.env.local", "docs/AGENTS.md")
    raw(tdd_repo.repo, "commit", "-q", "-m", "environment files")
    raw(tdd_repo.repo, "push", "-q", "origin", "main")


def answer_lines() -> list[str]:
    return [oc_tool("read"), oc_finish("tool-calls"), oc_text("It says so.\n" + text_of()), oc_finish()]


def test_a_v2_delegate_answers_from_a_checkout_without_environment_files_and_with_no_token(
    delegate_run, install_v2, committed_env, monkeypatch
):  # SCN-DLG-154, SCN-OCV-56 at the pass
    for name in ("GITHUB_TOKEN", "CI_JOB_TOKEN", "L4_FORGE_TOKEN", "GITLAB_TOKEN"):
        monkeypatch.setenv(name, "secret-value-0123456789")
    seen = {}

    def look(req):
        seen.update(
            env=(req.cwd / ".env").exists(), local=(req.cwd / "config" / ".env.local").exists(),
            agents=(req.cwd / "docs" / "AGENTS.md").exists(), mode=req.permission_policy.mode,
            tokens=sorted(n for n in req.env if n.endswith("_TOKEN")), profile=req.profile.opencode_options().cli_major,
        )  # fmt: skip

    adapter = install_v2(ScriptedOpenCodeV2([answer_lines()], inspect=look))
    run = delegate_run([blocked("technical")], profiles={"dlg": OPENCODE_V2_PROFILE})
    assert seen == {"env": False, "local": False, "agents": False, "mode": "read_only", "tokens": [], "profile": 2}
    assert status_of(run) == "answered" and len(adapter.requests) == 1
    (result,) = results(run)
    assert (result["status"], result["cli"]) == ("answered", "opencode")


def test_a_claim_that_cites_a_removed_environment_file_still_resolves_against_the_git_tree(
    delegate_run, install_v2, committed_env
):
    claim = {"ref": ".env:1", "quote": CANARY, "claim": "the file holds the canary"}
    install_v2(ScriptedOpenCodeV2([[oc_tool("read"), oc_text(text_of(checked=[claim])), oc_finish()]]))
    run = delegate_run([blocked("technical")], profiles={"dlg": OPENCODE_V2_PROFILE})
    assert status_of(run) == "answered"  # the checkout lost the file, the git tree the claims resolve against did not


def test_scn_dlg_156_a_mask_that_fails_defers_the_question_and_starts_no_call(
    delegate_run, install_v2, committed_env, monkeypatch
):
    def broken(root):
        raise PermissionError("cannot remove")

    monkeypatch.setattr(pass_module, "mask_env_files", broken)
    adapter = install_v2(ScriptedOpenCodeV2([answer_lines()]))
    run = delegate_run([blocked("technical")], profiles={"dlg": OPENCODE_V2_PROFILE})
    assert run.code == 11 and adapter.requests == []  # the unit keeps its exit code, no agent started
    assert run.events("question.answered") == [] and status_of(run) == "open"
    (result,) = results(run)
    assert result["status"] == "deferred"  # counted as an attempt, so a lasting failure escalates (L4-DLG-013)


def test_scn_dlg_157_a_v1_call_that_hits_a_limit_then_a_v2_call_get_two_trees(
    delegate_run, install_cli, install_v2, committed_env
):
    seen = {}
    install_cli(
        "opencode",
        ScriptedOpenCode([[RATE_LIMITED]], inspect=lambda r: seen.update(v1=((r.cwd / ".env").exists(), r.cwd))),
    )
    install_v2(
        ScriptedOpenCodeV2([answer_lines()], inspect=lambda r: seen.update(v2=((r.cwd / ".env").exists(), r.cwd)))
    )
    other_model = {**OPENCODE_V2_PROFILE, "model": "opencode-go/other-model-1"}  # a limit cools the profile's model
    run = delegate_run(
        [blocked("technical")], profiles={"dlg": OPENCODE_PROFILE, "dlg2": other_model},
        roles={"delegate": ["dlg", "dlg2"]},
    )  # fmt: skip
    assert seen["v1"][0] is True and seen["v2"][0] is False and seen["v1"][1] != seen["v2"][1]
    assert status_of(run) == "answered"
    assert not seen["v1"][1].exists() and not seen["v2"][1].exists()  # both trees are removed with the pass


class RealBinaryProbeV2(ScriptedOpenCodeV2):
    def __init__(self, ctx: ProbeCtx) -> None:
        super().__init__([])
        self._ctx = ctx

    def probe(self, profile, step, ctx):
        return probe_opencode_v2(profile, step, self._ctx)


def test_scn_dlg_158_a_v2_delegate_on_a_v1_binary_escalates_and_does_not_defer(delegate_run, install_v2, tmp_path):
    adapter = install_v2(RealBinaryProbeV2(ctx_with(tmp_path, V1_BINARY, "opencode2")))
    run = delegate_run([blocked("technical")], profiles={"dlg": OPENCODE_V2_PROFILE})
    assert adapter.requests == []
    (result,) = results(run)
    assert result["status"] == "escalated" and result["reason"].startswith("no delegate profile is usable:")
    assert "opencode2 1.18.34 is OpenCode v1; this profile runs v2" in result["reason"]
    assert not [e for e in results(run) if e["status"] == "deferred"] and run.code == 11
