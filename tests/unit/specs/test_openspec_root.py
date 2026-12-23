"""L4-OSP-002: OpenSpec must have read this repository, and a store-only repository is refused by name."""

import json
from pathlib import Path

import pytest

from l4.config.schema import L4Config
from l4.doctor.context import CmdResult
from l4.exitcodes import ExitCode
from l4.specs.base import ForeignRootError
from l4.specs.detect import require_framework, store_reference
from l4.specs.openspec import OpenSpecCli, OpenSpecProvider

RECORDED = Path(__file__).resolve().parents[2] / "fixtures" / "recorded" / "openspec" / "1.14.0"
ARGS = ("validate", "shared-change", "--strict", "--json")


def cli(repo: Path, env, reply: dict) -> OpenSpecCli:
    repo.mkdir(exist_ok=True)
    return OpenSpecCli(repo, env, runner=lambda *a: CmdResult(0, json.dumps(reply), ""))


def config(repo: Path, text: str) -> Path:
    (repo / "openspec").mkdir(parents=True, exist_ok=True)
    (repo / "openspec" / "config.yaml").write_text(text)
    return repo


def test_the_root_of_an_ancestor_is_refused(tmp_path: Path, fake_install):
    """SCN-DET-08, with the reply 1.14.0 gives in a folder below another OpenSpec root: valid, and not ours."""
    reply = json.loads((RECORDED / "root-ancestor.json").read_text())
    assert reply["root"]["source"] == "nearest" and reply["items"][0]["valid"] is True
    reply["root"]["path"] = str(tmp_path)
    with pytest.raises(ForeignRootError, match="another OpenSpec root") as err:
        cli(tmp_path / "repo", fake_install, reply).run_json(*ARGS)
    assert err.value.code is ExitCode.REJECTED


@pytest.mark.parametrize("source", ["declared", "store", "global_default", None])
def test_any_source_but_nearest_is_refused(tmp_path: Path, fake_install, source):
    reply = {"items": [], "root": {"path": str(tmp_path / "repo"), "source": source}}
    with pytest.raises(ForeignRootError, match=str(source)):
        cli(tmp_path / "repo", fake_install, reply).run_json(*ARGS)


@pytest.mark.parametrize(
    "root",
    [
        {"source": "nearest", "store_id": "team"},
        {"source": "nearest", "path": None},
        {"source": "nearest", "path": "a\0b"},
        "nearest",
        [],
    ],
)
def test_a_store_id_or_a_malformed_root_is_refused(tmp_path: Path, fake_install, root):
    if isinstance(root, dict):
        root = {"path": str(tmp_path / "repo"), **root}
    with pytest.raises(ForeignRootError):
        cli(tmp_path / "repo", fake_install, {"items": [], "root": root}).run_json(*ARGS)


def test_this_repository_is_accepted_through_a_symlink_and_an_error_reply_has_no_root(tmp_path: Path, fake_install):
    (tmp_path / "repo").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "repo")
    good = {"items": [], "root": {"path": str(tmp_path / "link"), "source": "nearest"}}
    assert cli(tmp_path / "repo", fake_install, good).run_json(*ARGS).data == good
    for none in ({"status": [{"code": "unknown_item"}]}, {"status": [], "root": None}):
        assert cli(tmp_path / "repo", fake_install, none).run_json(*ARGS).data == none


def test_a_store_only_repository_is_refused_instead_of_looking_empty(tmp_path: Path, fake_install):
    """SCN-OSP-N3."""
    repo = config(tmp_path / "repo", "store: team-plans\n")
    with pytest.raises(ForeignRootError, match="team-plans"):
        OpenSpecProvider(repo, fake_install).list_units()
    with pytest.raises(ForeignRootError, match="team-plans"):
        require_framework(L4Config(), repo)


@pytest.mark.parametrize("folder", ["specs", "changes"])
def test_a_repository_with_its_own_specs_or_changes_works_whatever_store_says(tmp_path: Path, fake_install, folder):
    """OpenSpec's store-optional layout: it ignores `store:` in a real root, so L4 does too."""
    repo = config(tmp_path / "repo", "store: team-plans\n")
    (repo / "openspec" / folder).mkdir()
    (repo / "openspec" / "changes" / "own").mkdir(parents=True)
    assert [u.name for u in OpenSpecProvider(repo, fake_install).list_units()] == ["own"]
    require_framework(L4Config(), repo)


@pytest.mark.parametrize("text", ["schema: spec-driven\n", "store:\n", "store: [a]\n", "- a\n", "store: {\n", ""])
def test_a_configuration_that_names_no_store_is_no_store_only_repository(tmp_path: Path, fake_install, text):
    repo = config(tmp_path / "repo", text)
    assert store_reference(repo).only is None
    assert OpenSpecProvider(repo, fake_install).list_units() == []


def test_the_references_are_read_in_both_forms_and_the_yml_name_counts(tmp_path: Path):
    repo = config(tmp_path / "repo", "references:\n  - rs\n  - id: gateway\n    remote: git@host:g.git\n  - 3\n")
    assert store_reference(repo).references == ("rs", "gateway")
    (repo / "openspec" / "config.yaml").rename(repo / "openspec" / "config.yml")
    assert store_reference(repo).references == ("rs", "gateway")


def test_a_symlinked_configuration_is_not_followed(tmp_path: Path):
    outside = tmp_path / "outside.yaml"
    outside.write_text("store: team-plans\n")
    (tmp_path / "repo" / "openspec").mkdir(parents=True)
    (tmp_path / "repo" / "openspec" / "config.yaml").symlink_to(outside)
    assert store_reference(tmp_path / "repo").only is None
