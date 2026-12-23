"""`l4 store list` and `l4 store import` through the command line (L4-STO-001, -002, -004, -005; store-import D5, D6).
OpenSpec is replaced at its one seam (`OpenSpecCli.run_json`); SCN-STO-10 against the real CLI is in
test_store_live.py."""

import json
from pathlib import Path

import pytest
import yaml

from l4.cli import main
from l4.config.loader import load_config
from l4.specs.detect import collect_units
from l4.specs.openspec import CliResult, OpenSpecCli
from l4.specs.providers import providers_for

from .conftest import API, GATES, REMOTE, TASKS, WEB, World, delta, main_spec

CHANGE = "openspec/changes/add-plan"


@pytest.fixture
def openspec(monkeypatch) -> list[dict]:
    """The reply of `validate`: valid unless a test appends issues. `calls` holds the files present at each call."""
    issues: list[dict] = []

    def run_json(self, *args):
        assert args[0] == "validate" and "--strict" in args
        item = {"id": args[1], "valid": not issues, "issues": issues}
        return CliResult(args, 0, {"items": [item]})

    monkeypatch.setattr(OpenSpecCli, "run_json", run_json)
    return issues


def configure(world: World, **changes: str) -> None:
    store = {"id": "team-plans", "remote": REMOTE, "component": "web-app", **changes}
    world.app.write({".l4/config.yaml": yaml.safe_dump({"version": 1, "spec": {"openspec": {"store": store}}})})


def run(world: World, *args: str) -> int:
    return main(["store", *args, "--repo", str(world.app.path)], environ=world.environ)


def take(world: World, *args: str, name: str = "add-plan") -> int:
    return run(world, "import", name, "--store-dir", str(world.store.path), *args)


def tree(world: World) -> dict[str, bytes]:
    root = world.app.path
    return {
        str(p.relative_to(root)): p.read_bytes()
        for p in root.rglob("*")
        if p.is_file() and ".git" not in p.relative_to(root).parts
    }


def folders(world: World) -> set[str]:
    return {str(p.relative_to(world.app.path)) for p in (world.app.path / "openspec").rglob("*") if p.is_dir()}


def assert_refused(world: World, capsys, *args: str, say: str, code: int = 14, name: str = "add-plan") -> str:
    before, dirs = tree(world), folders(world)
    assert take(world, *args, name=name) == code
    err = capsys.readouterr().err
    assert say in err, err
    assert "Traceback" not in err
    assert tree(world) == before and folders(world) == dirs
    return err


@pytest.fixture
def ready(world: World, openspec) -> World:
    configure(world)
    return world


@pytest.mark.parametrize("argv", [["list"], ["import", "add-plan"], ["return", "add-plan", "--evidence", "x"]])
def test_scn_sto_01_no_store_is_configured(world, capsys, argv):
    assert run(world, *argv) == 2
    assert "spec.openspec.store" in capsys.readouterr().err
    assert not (world.tmp / "cache").exists()


def test_scn_sto_02_the_own_units_are_unaffected(ready):
    ready.change()
    ready.app.write({"openspec/changes/own-change/proposal.md": "x\n"})
    cfg = load_config(ready.app.path)
    assert cfg.spec.openspec.store is not None
    units = collect_units(providers_for(cfg, ready.app.path, ready.environ))
    assert [u.name for u in units] == ["own-change"]
    assert not (ready.tmp / "cache" / "stores").exists()


def test_scn_sto_03_one_of_two_components(ready, capsys):
    head = ready.change()
    assert take(ready, "--spec", "plans") == 0
    out = capsys.readouterr().out
    assert (ready.app.path / CHANGE / "tasks.md").read_text() == "# Tasks\n\n" + WEB
    for omitted in ("0. Gates", "2. Service", "3. Sign-off"):
        assert omitted in out
    assert "now part of this repository" in out
    record = json.loads((ready.app.path / CHANGE / "store.json").read_text())
    assert record["store"] == "team-plans" and record["commit"] == head and record["change"] == "add-plan"
    assert record["component"] == "web-app" and record["capabilities"] == ["plans"]
    assert [t["id"] for t in record["tasks"]] == ["1.1", "1.2"]
    assert all(len(t["digest"]) == 64 for t in record["tasks"])
    assert record["omitted_groups"] == ["0. Gates", "2. Service", "3. Sign-off"]
    text = (ready.app.path / CHANGE / "store.json").read_text()
    assert REMOTE not in text and str(ready.tmp) not in text
    assert (ready.app.path / CHANGE / ".openspec.yaml").read_text() == "schema: spec-driven\n"
    assert (ready.app.path / CHANGE / "design.md").read_text() == "# Design\n"
    assert (ready.app.path / CHANGE / "proposal.md").read_text().startswith("## Why")
    assert "openspec/changes" not in ready.app.git("log", "--name-only", "--format=")  # never committed


def test_the_import_reads_the_configured_remote(ready, capsys):
    ready.change()
    ready.publish()
    assert run(ready, "import", "add-plan", "--spec", "plans") == 0
    assert (ready.app.path / CHANGE / "tasks.md").is_file()


def test_scn_sto_04_no_marker(ready, capsys):
    ready.change(tasks=GATES + "\n## 1. web-app page\n\n- [ ] 1.1 Show the plan\n")
    assert_refused(ready, capsys, say="<!-- l4:component=web-app -->")


def test_scn_sto_05_the_capabilities_of_a_shared_change_must_be_named(ready, capsys):
    ready.change(specs={"plans": delta("ADDED", "Plans", "keep plans"), "bills": delta("ADDED", "Bills", "bill")})
    assert_refused(ready, capsys, say="bills, plans")
    assert take(ready, "--spec", "plans") == 0
    assert not (ready.app.path / CHANGE / "specs" / "bills").exists()


def test_a_change_of_this_component_only_takes_every_delta(ready):
    ready.change(
        tasks=GATES + "\n" + WEB,
        specs={"plans": delta("ADDED", "Plans", "keep plans"), "web/bills": delta("ADDED", "Bills", "bill")},
    )
    assert take(ready) == 0
    assert (ready.app.path / CHANGE / "specs/web/bills/spec.md").is_file()
    assert (ready.app.path / CHANGE / "specs/plans/spec.md").is_file()


def test_scn_sto_06_the_committed_text_is_imported(ready):
    ready.change()
    ready.store.write({f"{CHANGE}/proposal.md": "edited\n"})
    assert take(ready, "--spec", "plans") == 0
    assert (ready.app.path / CHANGE / "proposal.md").read_text().startswith("## Why")


def test_scn_sto_07_a_symlink_in_the_change(ready, capsys):
    ready.change()
    (ready.store.path / CHANGE / "design.md").unlink()
    (ready.store.path / CHANGE / "design.md").symlink_to("/etc/hosts")
    ready.store.commit()
    assert_refused(ready, capsys, "--spec", "plans", say="symbolic link")


def test_scn_sto_08_an_open_gate(ready, capsys):
    ready.change(tasks=TASKS.replace("- [x] 0.1", "- [ ] 0.1"))
    assert_refused(ready, capsys, "--spec", "plans", say="0.1 Review done")


SCHEMA = "name: reviewed\nartifacts:\n  - id: review\n    generates: review.md\n"


def reviewed(world: World, *, tasks: str = TASKS, review: str | None = "GO\n", schema: str = "reviewed") -> None:
    extra: dict[str, str | None] = {".openspec.yaml": f"schema: {schema}\n"}
    if review is not None:
        extra["review.md"] = review
    world.store.commit({"openspec/schemas/reviewed/schema.yaml": SCHEMA})
    world.change(tasks=tasks, extra=extra)


def test_scn_sto_15_the_review_is_missing(ready, capsys):
    reviewed(ready, review=None)
    assert_refused(ready, capsys, "--spec", "plans", say="review.md is missing")


@pytest.mark.parametrize("tasks", [WEB + "\n" + API, "## 0. Gates\nnone yet\n\n" + WEB + "\n" + API])
def test_scn_sto_15_the_gates_are_missing(ready, capsys, tasks):
    reviewed(ready, tasks=tasks)
    assert_refused(ready, capsys, "--spec", "plans", say="group 0")


def test_a_reviewed_change_with_ticked_gates_is_imported_and_the_output_says_why(ready, capsys):
    reviewed(ready, review="NO-GO\n\nlater: GO\n")
    assert take(ready, "--spec", "plans") == 0
    assert "gates" in capsys.readouterr().out
    assert not (ready.app.path / CHANGE / "review.md").exists()


def test_the_schema_of_the_store_config_counts_when_the_change_names_none(ready, capsys):
    ready.store.commit({"openspec/schemas/reviewed/schema.yaml": SCHEMA, "openspec/config.yaml": "schema: reviewed\n"})
    ready.change(extra={".openspec.yaml": "created: 2026-01-02\n"})
    assert_refused(ready, capsys, "--spec", "plans", say="review.md is missing")


@pytest.mark.parametrize("schema", ["unknown", "../x"])
def test_a_schema_that_cannot_be_read_is_refused(ready, capsys, schema):
    reviewed(ready, schema=schema)
    assert_refused(ready, capsys, "--spec", "plans", say="schema")


@pytest.mark.parametrize("path", [f"{CHANGE}/proposal.md", "openspec/changes/archive/2026-01-02-add-plan/proposal.md"])
def test_scn_sto_09_a_duplicate_name(ready, capsys, path):
    ready.change()
    ready.app.write({path: "mine\n"})
    assert_refused(ready, capsys, "--spec", "plans", say="already")


def test_every_task_done_already(ready, capsys):
    ready.change(tasks=TASKS.replace("- [ ] 1.", "- [x] 1."))
    assert_refused(ready, capsys, "--spec", "plans", say="done already")


def test_a_change_without_a_spec_delta_is_refused_with_the_reason(ready, capsys):
    ready.change()
    ready.store.commit({f"{CHANGE}/specs/plans/spec.md": None})
    assert_refused(ready, capsys, say="has no spec delta")


def test_a_change_the_store_does_not_have(ready, capsys):
    assert_refused(ready, capsys, say="no such change")


GREET = main_spec("greet", "Greet", "greet a named user")
LOUDER = {"greet": delta("MODIFIED", "Greet", "greet a named user loudly")}


def modified(world: World, *, baseline: str | None = GREET) -> None:
    if baseline is not None:
        world.store.commit({"openspec/specs/greet/spec.md": baseline})
    world.change(tasks=GATES + "\n" + WEB, specs=LOUDER)


def test_scn_sto_10_the_store_main_spec_is_written_as_the_baseline(ready, capsys):
    modified(ready)
    assert take(ready) == 0
    assert (ready.app.path / "openspec/specs/greet/spec.md").read_text() == GREET
    assert "openspec/specs/greet/spec.md" in capsys.readouterr().out


def test_the_same_baseline_is_kept_whatever_its_line_ends(ready):
    modified(ready)
    ready.app.write({"openspec/specs/greet/spec.md": GREET.replace("\n", "\r\n")})
    assert take(ready) == 0
    assert b"\r\n" in (ready.app.path / "openspec/specs/greet/spec.md").read_bytes()


def test_scn_sto_11_the_baselines_differ(ready, capsys):
    modified(ready)
    ready.app.write({"openspec/specs/greet/spec.md": main_spec("greet", "Greet", "greet politely")})
    assert_refused(ready, capsys, say="greet")


def test_a_modified_capability_the_store_has_no_spec_of_is_refused(ready, capsys):
    modified(ready, baseline=None)
    assert_refused(ready, capsys, say="openspec/specs/greet/spec.md")


def test_scn_sto_12_validation_fails(ready, openspec, capsys):
    modified(ready)
    openspec.append({"level": "ERROR", "path": "specs/greet/spec.md", "message": "no scenario here"})
    assert_refused(ready, capsys, say="specs/greet/spec.md: no scenario here")


def test_a_write_that_fails_removes_what_was_written(ready, capsys, monkeypatch):
    from l4 import fsutil

    modified(ready)
    real = fsutil.write_inside

    def failing(root: Path, rel: str, data: bytes, **kwargs) -> None:
        if rel.endswith("store.json"):
            raise OSError("disk full")
        real(root, rel, data, **kwargs)

    monkeypatch.setattr("l4.store.importer.write_inside", failing)
    assert_refused(ready, capsys, say="disk full", code=1)


def test_a_linked_openspec_folder_of_this_repository_is_not_written_through(ready, capsys, tmp_path):
    ready.change()
    outside = tmp_path / "outside"
    outside.mkdir()
    (ready.app.path / "openspec" / "changes").symlink_to(outside)
    assert take(ready, "--spec", "plans") != 0
    assert not list(outside.iterdir())


def test_list_shows_each_open_change_and_this_components_part(ready, capsys):
    ready.change()
    head = ready.change("only-api", tasks=GATES + "\n" + API)
    assert run(ready, "list", "--store-dir", str(ready.store.path)) == 0
    out = capsys.readouterr().out
    assert head[:12] in out
    assert "add-plan: 2 open of 2 tasks for web-app" in out
    assert "only-api: no group for web-app" in out
    assert "team-plans" in out


def test_a_capability_new_here_without_a_purpose_is_said(ready, capsys):
    text = delta("ADDED", "Plans", "keep plans").split("## ADDED", 1)[1]
    ready.change(specs={"plans": "## ADDED" + text})
    assert take(ready, "--spec", "plans") == 0
    out = capsys.readouterr().out
    assert "warning:" in out and "## Purpose" in out and "plans" in out
