"""The OpenCode v2 read-only configuration (L4-OCV-014; SCN-OCV-53, SCN-OCV-54): the allow-list of the delegate's mode,
pinned against the configuration the live probe of `@opencode/cli` 2.2.6 ran (`tests/fixtures/recorded/opencode/2.2.6`).
v2's permission actions are free-form strings and an unknown one is accepted silently, so the exact strings matter.
Nothing here starts a process."""

import json
from pathlib import Path

import pytest

from l4.agents.base import PermissionPolicy
from l4.agents.opencode_v2 import READ_ONLY_STEPS, config_content_v2, step_bound
from l4.config.schema import Profile

RECORDED = Path(__file__).parents[2] / "fixtures" / "recorded" / "opencode" / "2.2.6"
RESULT_DIR = Path("/tmp/l4-step/result")
PAID, FREE = "opencode-go/deepseek-v4.1-flash", "opencode/big-pickle"
READ_ONLY, IMPLEMENT, JUDGE = PermissionPolicy("read_only"), PermissionPolicy("implement"), PermissionPolicy("judge")
EXEMPT_ALLOWS = {"read", "glob", "grep"}
OFFERED_ACTIONS = (
    "shell", "edit", "write", "patch", "webfetch", "websearch", "question", "skill", "subagent", "todo", "schedule",
    "artifact", "list", "lsp", "execute",
)  # fmt: skip


def probe_config(name: str) -> dict:
    """The probe's own configuration file, its placeholder replaced by the directory these tests render with."""
    text = (RECORDED / f"read-only-{name}.config.json").read_text().replace("RESULT_DIR", str(RESULT_DIR))
    return json.loads(text)


def profile(model: str = PAID, **options) -> Profile:
    return Profile(adapter="opencode", model=model, vendor="unknown", options={"cli_major": 2, **options})


def read_only(model: str = PAID, **options) -> dict:
    return json.loads(config_content_v2(READ_ONLY, RESULT_DIR, model, profile(model, **options).opencode_options()))


# -- SCN-OCV-53: the probed allow-list, for a paid and a free model ----------------------------------


@pytest.mark.parametrize(("model", "fixture"), [(PAID, "keyed"), (FREE, "free")])
def test_scn_ocv_53_the_permissions_and_lsp_are_the_ones_the_probe_ran(model, fixture):
    rendered, probed = read_only(model), probe_config(fixture)
    assert rendered["permissions"] == probed["permissions"]  # the order is part of the contract (last match wins)
    assert rendered["lsp"] is False and probed["lsp"] is False
    assert {k: v for k, v in rendered.items() if k not in ("agents", "lsp")} == {
        k: v for k, v in probed.items() if k not in ("agents", "lsp")
    }  # the `$schema`, `snapshots`, `share` and `update` keys too


def test_scn_ocv_53_the_free_model_gets_the_same_configuration_as_the_paid_one():
    assert read_only(FREE) == read_only(PAID)  # no `ask` and no sentinel: the probe ran the free tier with this one


def test_scn_ocv_53_the_step_bound_is_a_fixed_25_not_the_probes_40():
    assert READ_ONLY_STEPS == 25 and probe_config("keyed")["agents"]["build"]["steps"] == 40
    assert read_only()["agents"] == {"build": {"steps": 25}}
    assert step_bound(READ_ONLY, None) == 25


def test_scn_ocv_53_the_shape_of_the_allow_list_is_what_the_spec_says():
    rules = read_only()["permissions"]
    allows = [r for r in rules if r["effect"] == "allow" and r["action"] != "external_directory"]
    assert {r["action"] for r in allows} == EXEMPT_ALLOWS
    assert rules[0] == {"action": "*", "resource": "*", "effect": "deny"}  # the refuse-all first: the last match wins
    assert [r["resource"] for r in rules if r["action"] == "read" and r["effect"] == "deny"] == ["*.env", "*.env.*"]
    read_allow = rules.index({"action": "read", "resource": "*", "effect": "allow"})
    assert read_allow < rules.index({"action": "read", "resource": "*.env", "effect": "deny"})  # denials after it
    external = [r for r in rules if r["action"] == "external_directory"]
    assert external == [
        {"action": "external_directory", "resource": "*", "effect": "deny"},
        {"action": "external_directory", "resource": f"{RESULT_DIR}/**", "effect": "allow"},
        {"action": "external_directory", "resource": f"{RESULT_DIR}/*", "effect": "allow"},
    ]


@pytest.mark.parametrize("action", OFFERED_ACTIONS)
def test_scn_ocv_53_no_other_action_is_allowed(action):
    assert not [r for r in read_only()["permissions"] if r["action"] == action]  # only the first rule refuses it


def test_scn_ocv_53_options_tools_and_steps_do_not_apply():
    plain = read_only()
    assert read_only(tools=["bash", "edit", "write"], steps={"implement": 500, "judge": 9}) == plain
    assert read_only(FREE, tools=["bash"]) == read_only(FREE)


def test_scn_ocv_53_an_output_limit_adds_its_block_and_keeps_the_rest():
    keyed = read_only(max_output_tokens=65536)
    assert keyed["providers"] == {"opencode-go": {"models": {"deepseek-v4.1-flash": {"limit": {"output": 65536}}}}}
    assert {k: v for k, v in keyed.items() if k != "providers"} == read_only()


# -- SCN-OCV-54: the other modes do not change -------------------------------------------------------

GOLDEN = json.loads((Path(__file__).parents[2] / "fixtures" / "opencode_v2_configs_0462.json").read_text())
BEFORE = {  # `config_content_v2` of 0.4.62 (before this change) for `/tmp/l4-step/result`, with no options
    (key.split("|")[0], key.split("|")[1]): text for key, text in GOLDEN.items()
}


@pytest.mark.parametrize(("mode", "model"), list(BEFORE))
def test_scn_ocv_54_implement_and_judge_configurations_are_byte_identical_and_have_no_lsp(mode, model):
    out = config_content_v2(PermissionPolicy(mode), RESULT_DIR, model, None)
    assert out == BEFORE[(mode, model)] and "lsp" not in json.loads(out)
    assert config_content_v2(PermissionPolicy(mode), RESULT_DIR, model, profile(model).opencode_options()) == out
