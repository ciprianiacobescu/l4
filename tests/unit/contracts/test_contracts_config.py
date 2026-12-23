"""The `contracts` list of `.l4/config.yaml` (L4-CTR-001, contract-drift D1)."""

import re
from pathlib import Path

import pytest
import yaml

from l4.config.loader import ConfigSchemaError, load_config
from l4.config.schema import L4Config
from l4.exitcodes import ExitCode

SPEC = Path(__file__).resolve().parents[3] / "docs" / "SPEC.md"
TOKEN = "ghp_" + "a1B2c3D4" * 5


def entry(**source: str) -> dict:
    base = {"remote": "git@git.example.invalid:acme/scheduler.git", "ref": "main", "path": "api/openapi.yaml"}
    return {
        "id": "scheduler-api",
        "copy": "fixtures/scheduler.openapi.yaml",
        "format": "openapi",
        "source": {**base, **source},
    }


def load(tmp_path: Path, contracts: list) -> L4Config:
    (tmp_path / ".l4").mkdir(exist_ok=True)
    (tmp_path / ".l4" / "config.yaml").write_text(yaml.safe_dump({"version": 1, "contracts": contracts}))
    return load_config(tmp_path)


def test_the_list_is_empty_by_default() -> None:
    assert L4Config().contracts == []


@pytest.mark.parametrize(
    "remote",
    [
        "git@git.example.invalid:acme/scheduler.git",
        "ssh://git@git.example.invalid:2222/acme/scheduler.git",
        "ssh://git.example.invalid/acme/scheduler.git",
        "https://git.example.invalid/acme/scheduler.git",
    ],
)
def test_a_safe_entry_loads_and_keeps_its_keys(tmp_path: Path, remote: str) -> None:
    cfg = load(tmp_path, [entry(remote=remote, ref="release/1.x")])
    assert cfg.contracts[0].source.remote == remote
    dumped = cfg.model_dump(mode="json")
    assert dumped["contracts"][0]["copy"] == "fixtures/scheduler.openapi.yaml"
    assert L4Config.model_validate(dumped).contracts == cfg.contracts


def test_the_bytes_format_loads(tmp_path: Path) -> None:
    assert load(tmp_path, [{**entry(), "format": "bytes"}]).contracts[0].format == "bytes"


UNSAFE = [  # (key that must be named, entry)
    ("copy", {**entry(), "copy": "../outside.yaml"}),
    ("copy", {**entry(), "copy": "a/../../outside.yaml"}),
    ("copy", {**entry(), "copy": "/etc/passwd"}),
    ("copy", {**entry(), "copy": ""}),
    ("source.path", entry(path="../api.yaml")),
    ("source.path", entry(path="/api.yaml")),
    ("source.ref", entry(ref="-upload-pack=x")),
    ("source.ref", entry(ref="main:refs/heads/x")),
    ("source.ref", entry(ref="a..b")),
    ("source.remote", entry(remote=f"https://oauth2:{TOKEN}@git.example.invalid/acme/scheduler.git")),
    ("source.remote", entry(remote=f"https://{TOKEN}@git.example.invalid/acme/scheduler.git")),
    ("source.remote", entry(remote=f"ssh://git:{TOKEN}@git.example.invalid/acme/scheduler.git")),
    ("source.remote", entry(remote=f"ssh://{TOKEN}@git.example.invalid/acme/scheduler.git")),
    ("source.remote", entry(remote=f"{TOKEN}@git.example.invalid:acme/scheduler.git")),
    ("source.remote", entry(remote=f"https://git.example.invalid/acme/scheduler.git?token={TOKEN}")),
    ("source.remote", entry(remote="ext::sh -c id")),
    ("source.remote", entry(remote="file:///tmp/scheduler.git")),
    ("source.remote", entry(remote="/tmp/scheduler.git")),
    ("source.remote", entry(remote="-oProxyCommand=x@host:a/b")),
    ("source.remote", entry(remote="git@-oProxyCommand=x:a/b")),
    ("source.remote", entry(remote="ssh://-oProxyCommand=x/a/b")),
    ("id", {**entry(), "id": "Has_Upper"}),
    ("id", {**entry(), "id": "../x"}),
    ("id", {**entry(), "id": "a" * 65}),
    ("format", {**entry(), "format": "xml"}),
]


@pytest.mark.parametrize(("key", "bad"), UNSAFE)
def test_scn_ctr_02_an_unsafe_entry_is_refused(tmp_path: Path, key: str, bad: dict) -> None:
    with pytest.raises(ConfigSchemaError) as caught:
        load(tmp_path, [bad])
    assert caught.value.code == ExitCode.USAGE_ERROR
    assert f"$.contracts[0].{key}" in str(caught.value)
    assert TOKEN not in str(caught.value)


def test_two_entries_with_one_id_are_refused(tmp_path: Path) -> None:
    with pytest.raises(ConfigSchemaError) as caught:
        load(tmp_path, [entry(), entry()])
    assert "contracts" in str(caught.value) and "scheduler-api" in str(caught.value)


def test_the_reference_configuration_shows_the_list() -> None:
    text = SPEC.read_text(encoding="utf-8")
    block = re.search(r"```yaml\n(.*?)\n```", text[text.index("### 3.2 Reference configuration") :], re.S)
    assert block and yaml.safe_load(block.group(1))["contracts"] == []
    example = re.search(r"^contracts: \[\].*\n((?:# .*\n)+)", block.group(1) + "\n", re.M)
    assert example, "a commented example follows the key"
    shown = "".join(line[2:] + "\n" for line in example.group(1).splitlines())
    cfg = L4Config.model_validate({"contracts": yaml.safe_load(shown)})
    assert cfg.contracts[0].id == "scheduler-api"
