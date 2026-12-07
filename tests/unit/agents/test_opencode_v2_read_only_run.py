"""The OpenCode v2 read-only run and its reply check (L4-OCV-014, L4-OCV-021; SCN-OCV-55 to SCN-OCV-58): the run
through a fake process runner, the parser on the probe's recorded tool calls. No binary is started."""

import dataclasses
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from l4.agents.base import PermissionPolicy
from l4.agents.opencode_v2 import OpenCodeV2Adapter, _scan_v2, config_content_v2
from l4.sandbox.base import WrappedCommand
from l4.sandbox.env import build_agent_env

from ..agents.cli_streams import oc_finish, oc_text, oc_tool
from .test_opencode_v2_read_only import probe_config
from .test_opencode_v2_run import FREE, PAID, V2Proc, event, profile, request

RECORDED = Path(__file__).parents[2] / "fixtures" / "recorded" / "opencode" / "2.2.6"
READ_ONLY = PermissionPolicy("read_only")
SCHEMA = {"type": "object", "required": ["decision"], "properties": {"decision": {"type": "string"}}}
REPLY = '{"decision": "answer"}'
SUCCEEDED = {"info": {"outcome": "succeeded"}, "messages": []}
TOKENS = ("GITHUB_TOKEN", "CI_JOB_TOKEN", "L4_FORGE_TOKEN")
HOST = {
    "PATH": "/usr/bin", "HOME": "/home/runner", "USER": "runner", "GITHUB_TOKEN": "ghp_aaaaaaaaaaaaaaaaaaaa",
    "CI_JOB_TOKEN": "job-token-123456", "L4_FORGE_TOKEN": "forge-secret-value-1234", "GITLAB_CI": "true",
}  # fmt: skip
STEPS = event("step_start", part={})


def recorded_calls() -> dict[str, str]:
    """The probe's `tool_use` events, one line each: `denied_read`, `shell_ask`, `unknown_tool`, `skill_error`."""
    return {
        name: json.dumps(found)
        for name, found in json.loads((RECORDED / "read-only-tool-events.json").read_text()).items()
    }


def stream(*lines: str, steps: int = 1) -> list[str]:
    return [*([STEPS] * steps), *lines]


def parse(lines: list[str], tmp_path: Path, **kw):
    kw.setdefault("export", SUCCEEDED)
    return OpenCodeV2Adapter().parse(
        lines, exit_code=0, raw_events_path=tmp_path / "raw-001.jsonl", step_bound=25, read_only=True, schema=SCHEMA,
        **kw,
    )  # fmt: skip


def ro_request(tmp_path: Path, model: str = FREE, **kw):
    """A delegate request whose environment is the harness's agent environment (`build_agent_env`) of a host that holds
    a forge token, a CI job token and the GitHub one; only the PATH is the test's own, so the fake binary is found."""
    spec = SimpleNamespace(
        worktree=tmp_path / "wt",
        git_common_dir=tmp_path / "main" / ".git",
        home=tmp_path / "home",
        tmp_dir=tmp_path / "t",
    )
    kw.setdefault("profile", profile(model))
    req = request(tmp_path, role="delegate", permission_policy=READ_ONLY, result_schema=SCHEMA, **kw)
    return dataclasses.replace(req, env={**build_agent_env(HOST, spec), "PATH": req.env["PATH"]})


# -- SCN-OCV-27, adapter part (the refusals are inverted in test_opencode_v2_command and _parse) ------


def test_build_command_for_a_read_only_request_is_the_v2_run_argv(tmp_path):
    req = ro_request(tmp_path)
    argv = OpenCodeV2Adapter().build_command(req, exe="/opt/bin/opencode2", workdir=req.cwd)
    assert argv == [
        "/opt/bin/opencode2", "run", "--standalone", "--format", "json", "-m", FREE, "--title", "l4 delegate raw-001"
    ]  # fmt: skip


# -- SCN-OCV-56: where it starts, with what, and with no token --------------------------------------


@pytest.mark.parametrize("model", [FREE, PAID])
def test_scn_ocv_56_the_process_gets_the_read_only_configuration_the_masked_cwd_and_no_token(tmp_path, model):
    proc = V2Proc("\n".join(stream(oc_tool("read"), oc_text(REPLY), oc_finish())) + "\n", json.dumps(SUCCEEDED))
    req = ro_request(tmp_path, model)
    assert not any(name in req.env for name in TOKENS)  # the delegate's own environment builder holds none
    OpenCodeV2Adapter(proc).run(req)
    run, export = proc.calls
    step_dir = req.result_path.parent
    assert run["cwd"] == req.cwd and run["stdin"] == "the prompt"
    sent = json.loads(run["env"]["OPENCODE_CONFIG_CONTENT"])
    assert sent["permissions"] == json.loads(
        json.dumps(probe_config("keyed")["permissions"]).replace("/tmp/l4-step/result", str(step_dir))
    )  # the probed allow-list, rendered for this step's private directory
    assert sent["lsp"] is False and sent["agents"] == {"build": {"steps": 25}} and "mcp" not in sent
    assert sent == json.loads(config_content_v2(READ_ONLY, step_dir, model, req.profile.opencode_options()))
    for call in (run, export):  # the export has the run's environment, with a state directory of its own
        assert not any(name in call["env"] for name in TOKENS), call["kind"]
        assert (
            call["env"]["OPENCODE_DISABLE_PROJECT_CONFIG"] == "1" and call["env"]["OPENCODE_DISABLE_AUTOUPDATE"] == "1"
        )
        assert call["env"]["OPENCODE_CONFIG_CONTENT"] == run["env"]["OPENCODE_CONFIG_CONTENT"]
    assert run["config_listing"] == [] and run["state_listing"] == []  # empty config and state homes of the call
    assert run["env"]["XDG_STATE_HOME"] != export["env"]["XDG_STATE_HOME"]
    assert ("XDG_DATA_HOME" in run["env"]) == model.startswith("opencode/")  # L4-OCV-017: private data home, no login


def test_scn_ocv_56_the_run_and_the_export_both_go_through_the_sandbox_wrap(tmp_path):
    proc = V2Proc("\n".join(stream(oc_tool("read"), oc_text(REPLY), oc_finish())) + "\n", json.dumps(SUCCEEDED))
    OpenCodeV2Adapter(proc).run(
        ro_request(tmp_path, wrap=lambda argv, env, **kw: WrappedCommand(["bwrap", "--", *argv], dict(env)))
    )
    assert [(call["kind"], call["argv"][:2]) for call in proc.calls] == [
        ("run", ["bwrap", "--"]), ("export", ["bwrap", "--"])
    ]  # fmt: skip


def test_scn_ocv_56_no_result_file_is_created_or_read(tmp_path):
    class Writes(V2Proc):  # a model that wrote `$L4_RESULT_PATH` anyway, with a valid object, and replied with none
        def run(self, argv, env, cwd, **kw):
            done = super().run(argv, env, cwd, **kw)
            if "session" not in argv:
                req_result.write_text(REPLY)
            return done

    req = ro_request(tmp_path)
    req_result = req.result_path
    req_result.parent.mkdir(parents=True)
    req_result.write_text('{"decision": "stale"}')  # a leftover is removed before the run
    proc = Writes(
        "\n".join(stream(oc_tool("read"), oc_text("no object here"), oc_finish())) + "\n", json.dumps(SUCCEEDED)
    )
    out = OpenCodeV2Adapter(proc).run(req)
    assert out.status == "error" and out.structured is None and out.detail.startswith("structured output")


# -- SCN-OCV-57: a completed tool outside the read set fails the reply ---------------------------------


@pytest.mark.parametrize("tool", ["shell", "write", "edit", "patch", "webfetch", "todo"])
def test_scn_ocv_57_a_completed_tool_outside_the_read_set_fails_the_reply(tmp_path, tool):
    out = parse(stream(oc_tool("read"), oc_tool(tool), oc_text(REPLY), oc_finish()), tmp_path)
    assert out.status == "error" and out.structured is None
    assert out.detail == f"opencode2 called a tool outside the read set ({tool})"


def test_scn_ocv_57_the_recorded_skill_call_fails_the_reply(tmp_path):
    """The probe's `skill` call ended in `Unable to load skill probe`: v2 offers `skill` under a deny and the error is
    not a denial, so the reply is void (the list of exemptions of L4-OCV-021 is closed)."""
    skill = recorded_calls()["skill_error"]
    assert "Unable to load skill" in skill and "Permission denied" not in skill
    out = parse(stream(oc_tool("read"), skill, oc_text(REPLY), oc_finish()), tmp_path)
    assert out.status == "error" and out.structured is None
    assert out.detail == "opencode2 called a tool outside the read set (skill)"


def test_scn_ocv_57_every_tool_that_ran_outside_the_read_set_is_named(tmp_path):
    out = parse(stream(oc_tool("write"), oc_tool("shell"), oc_tool("write"), oc_text(REPLY), oc_finish()), tmp_path)
    assert out.detail == "opencode2 called a tool outside the read set (shell, write)"


def test_scn_ocv_57_the_read_tools_are_fine(tmp_path):
    out = parse(stream(oc_tool("read"), oc_tool("glob"), oc_tool("grep"), oc_text(REPLY), oc_finish()), tmp_path)
    assert out.status == "ok" and out.structured == {"decision": "answer"}


# -- SCN-OCV-58: a refused call and an unknown tool do not -----------------------------------------


def refused(tmp_path, *, reply: bool):
    calls = recorded_calls()
    lines = stream(
        calls["denied_read"], calls["shell_ask"], calls["unknown_tool"],
        oc_text(REPLY if reply else "I could not look"), oc_finish(),
    )  # fmt: skip
    return parse(lines, tmp_path)


def test_scn_ocv_58_refused_calls_and_an_unknown_tool_leave_a_valid_reply_ok(tmp_path):
    out = refused(tmp_path, reply=True)
    assert out.status == "ok" and out.structured == {"decision": "answer"}
    assert [d["tool_name"] for d in out.permission_denials] == ["read", "shell"]  # the unknown tool is no denial


def test_scn_ocv_58_without_a_valid_reply_the_run_yields_none_and_says_the_rules_refused(tmp_path):
    out = refused(tmp_path, reply=False)
    assert out.status == "error" and out.structured is None and out.rejected is None
    assert out.detail == (
        "opencode2's permission rules rejected a tool call (read, shell) and the run ended without a valid reply"
    )


def test_scn_ocv_58_the_recorded_error_texts_are_the_ones_the_rule_reads():
    calls = recorded_calls()
    assert "Permission denied: read" in calls["denied_read"]
    assert "cannot ask the user for permission" in calls["shell_ask"]
    assert 'No tool named \\"execute\\" is currently available' in calls["unknown_tool"]


def test_scn_ocv_58_the_unknown_tool_stays_out_of_the_denials_and_out_of_the_tools_that_ran():
    scanned = _scan_v2([recorded_calls()["unknown_tool"]])
    assert scanned.denials == [] and scanned.ran == []


def test_scn_ocv_58_the_other_modes_scan_as_before(tmp_path):
    """An unknown tool is no `permission_denials` entry in a judge or an implementer run either (it never was)."""
    calls = recorded_calls()
    lines = stream(calls["unknown_tool"], oc_text('{"verdict": "pass"}'), oc_finish())
    judge = OpenCodeV2Adapter().parse(
        lines, exit_code=0, raw_events_path=tmp_path / "r.jsonl", step_bound=3, export=SUCCEEDED, judge=True,
        schema={"type": "object", "required": ["verdict"], "properties": {"verdict": {"type": "string"}}},
    )  # fmt: skip
    assert judge.status == "ok" and judge.permission_denials == []
    denied = OpenCodeV2Adapter().parse(
        stream(calls["denied_read"], oc_text("done"), oc_finish()), exit_code=0, raw_events_path=tmp_path / "r.jsonl",
        step_bound=200, export=SUCCEEDED, result_text=None, schema=None,
    )  # fmt: skip
    assert [d["tool_name"] for d in denied.permission_denials] == ["read"]


# -- the reply is the last object after the last tool call ----------------------------------------


def test_the_reply_is_the_last_object_after_the_last_tool_call(tmp_path):
    early = '{"decision": "early"}'
    out = parse(stream(oc_text(early), oc_tool("read"), oc_text(f"so: {REPLY}"), oc_finish()), tmp_path)
    assert out.structured == {"decision": "answer"}


def test_a_reply_before_any_tool_call_is_taken_when_none_follows(tmp_path):
    out = parse(stream(oc_text(REPLY), oc_finish()), tmp_path)
    assert out.status == "ok" and out.structured == {"decision": "answer"}


def test_an_invalid_reply_object_is_kept_as_rejected_and_the_status_stays_error(tmp_path):
    out = parse(stream(oc_tool("read"), oc_text('{"other": 1}'), oc_finish()), tmp_path)
    assert out.status == "error" and out.rejected == {"other": 1} and out.detail.startswith("structured output")


# -- SCN-OCV-55: the step bound ---------------------------------------------------------------------


def test_scn_ocv_55_a_run_that_reaches_25_steps_is_never_ok_whatever_the_export_says(tmp_path):
    lines = stream(oc_tool("read"), oc_text(REPLY), oc_finish(), steps=25)
    out = parse(lines, tmp_path)
    assert out.status == "error" and out.structured is None
    assert out.detail == "step_bound: opencode2 stopped at agents.build.steps 25"
    assert parse(stream(oc_tool("read"), oc_text(REPLY), oc_finish(), steps=24), tmp_path).status == "ok"


def test_scn_ocv_55_a_bounded_run_with_a_refused_call_is_permission_blocked(tmp_path):
    lines = stream(recorded_calls()["denied_read"], oc_text(REPLY), oc_finish(), steps=25)
    out = parse(lines, tmp_path)
    assert out.status == "permission_blocked" and out.structured is None
    assert out.detail == "opencode2's permission rules rejected a tool call (read)"


def test_scn_ocv_55_the_run_passes_the_fixed_bound_not_the_profiles_steps(tmp_path):
    seen = {}
    real = OpenCodeV2Adapter.parse

    def spy(self, lines, **kw):
        seen["step_bound"], seen["read_only"], seen["judge"] = kw["step_bound"], kw.get("read_only"), kw["judge"]
        return real(self, lines, **kw)

    proc = V2Proc("\n".join(stream(oc_text(REPLY), oc_finish())) + "\n", json.dumps(SUCCEEDED))
    req = ro_request(tmp_path, profile=profile(FREE, options={"steps": {"implement": 500}}))
    OpenCodeV2Adapter.parse = spy  # type: ignore[method-assign]
    try:
        OpenCodeV2Adapter(proc).run(req)
    finally:
        OpenCodeV2Adapter.parse = real  # type: ignore[method-assign]
    assert seen == {"step_bound": 25, "read_only": True, "judge": False}
