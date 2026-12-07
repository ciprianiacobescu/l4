"""A delegate runs on its profile's own pinned OpenCode major (L4-DLG-016, D6 of `delegate-opencode-v2`; SCN-DLG-158):
the `binary` probe step is the one rule, so a binary of the other major makes the profile unusable and the question
escalates, never defers. The probe results here are the real `_binary` ones, not scripted texts."""

from pathlib import Path

import pytest

from l4.agents.base import ProbeCtx
from l4.agents.opencode import probe_opencode
from l4.agents.opencode_v2 import probe_opencode_v2
from l4.config.schema import Profile
from l4.doctor.context import CmdResult

from ..availability.conftest import FakeRun
from .cli_adapters import OPENCODE_PROFILE, ScriptedOpenCode
from .conftest import blocked
from .test_pass import results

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
