"""`l4 store return` (L4-STO-006; store-import D7): only merged work is ticked, in a commit built beside the store."""

import json
import shutil
import subprocess

import pytest

from .conftest import GATES, REMOTE, TASKS, WEB, World
from .test_store_import import CHANGE, configure, openspec, run, take  # noqa: F401  (the openspec fixture)

LINK = "https://host.invalid/app/pull/7"
ARCHIVE = "openspec/changes/archive/2026-02-03-add-plan"
BRANCH = "l4-return/add-plan-web-app"


def land(world: World, *, done: tuple[str, ...] = ("1.1", "1.2"), archived: bool = True, edit=None) -> None:
    """Tick `done` in the imported change, archive it or not, and merge it: commit and push to `origin`."""
    tasks = world.app.path / CHANGE / "tasks.md"
    text = tasks.read_text()
    for number in done:
        text = text.replace(f"- [ ] {number} ", f"- [x] {number} ")
    tasks.write_text(edit(text) if edit else text)
    if archived:
        (world.app.path / ARCHIVE).parent.mkdir(parents=True, exist_ok=True)
        (world.app.path / CHANGE).rename(world.app.path / ARCHIVE)
    merge(world)


def merge(world: World) -> None:
    origin = world.tmp / "app.git"
    if not origin.exists():
        subprocess.run(["git", "init", "-q", "--bare", str(origin)], env=world.environ, check=True)
        world.app.git("remote", "add", "origin", str(origin))
    world.app.write({".gitignore": ".l4-out/\n"})
    world.app.commit()
    world.app.git("push", "-q", "origin", "main")


@pytest.fixture
def imported(world: World, openspec) -> World:  # noqa: F811
    configure(world)
    world.change()
    assert take(world, "--spec", "plans") == 0
    return world


def give_back(world: World, *args: str, evidence: str = LINK) -> int:
    return run(world, "return", "add-plan", "--evidence", evidence, *args)


def from_clone(world: World, *args: str) -> int:
    return give_back(world, "--store-dir", str(world.store.path), *args)


def snapshot_of(world: World) -> tuple[str, str]:
    return world.store.git("show-ref"), world.store.git("status", "--porcelain")


def assert_refused(world: World, capsys, say: str, code: int = 14) -> None:
    out = world.tmp / "no.patch"
    assert from_clone(world, "--output", str(out)) == code
    err = capsys.readouterr().err
    assert say in err, err
    assert not out.exists()


def test_scn_sto_13_merged_work_is_ticked_and_nothing_else_changes(imported, capsys):
    land(imported)
    before = snapshot_of(imported)
    patch = imported.tmp / "return.patch"
    assert from_clone(imported, "--output", str(patch)) == 0
    assert snapshot_of(imported) == before
    changed = [x for x in patch.read_text().split("\n") if x.startswith(("+", "-")) and x[:3] not in ("+++", "---")]
    assert changed == [
        "-- [ ] 1.1 Show the plan",
        "-- [ ] 1.2 Save the plan",
        f"+- [x] 1.1 Show the plan (evidence: {LINK})",
        f"+- [x] 1.2 Save the plan (evidence: {LINK})",
    ]
    imported.store.git("am", str(patch))
    assert (imported.store.path / CHANGE / "tasks.md").read_text() == TASKS.replace(
        "- [ ] 1.1 Show the plan", f"- [x] 1.1 Show the plan (evidence: {LINK})"
    ).replace("- [ ] 1.2 Save the plan", f"- [x] 1.2 Save the plan (evidence: {LINK})")


def test_without_output_the_patch_is_printed_alone(imported, capsys):
    land(imported)
    capsys.readouterr()
    assert from_clone(imported) == 0
    out = capsys.readouterr().out
    assert out.startswith("From ") and f"+- [x] 1.1 Show the plan (evidence: {LINK})" in out


def test_an_open_change_counts_and_only_its_done_tasks(imported, capsys):
    land(imported, done=("1.1",), archived=False)
    assert from_clone(imported) == 0
    out, err = capsys.readouterr()
    assert "+- [x] 1.1" in out and "+- [x] 1.2" not in out
    assert "1.2" in err


def test_work_that_is_not_merged_does_not_count(imported, capsys):
    merge(imported)
    tasks = imported.app.path / CHANGE / "tasks.md"
    tasks.write_text(tasks.read_text().replace("- [ ]", "- [x]"))
    imported.app.commit()  # committed here, not on origin
    assert_refused(imported, capsys, "nothing to tick")


def test_a_change_that_is_not_on_the_base_branch_is_refused(imported, capsys):
    shutil.rmtree(imported.app.path / CHANGE)
    merge(imported)
    assert_refused(imported, capsys, "is not on origin/main")


def test_scn_sto_14_the_store_archived_the_change(imported, capsys):
    land(imported)
    (imported.store.path / "openspec/changes/archive").mkdir()
    imported.store.git("mv", CHANGE, "openspec/changes/archive/2026-02-04-add-plan")
    imported.store.commit()
    assert_refused(imported, capsys, "archived")
    assert not (imported.store.path / CHANGE).exists()


def test_scn_sto_14_the_store_removed_the_change(imported, capsys):
    land(imported)
    imported.store.git("rm", "-rq", CHANGE)
    imported.store.commit()
    assert_refused(imported, capsys, "no such change")


@pytest.mark.parametrize(
    "before, after, say",
    [
        ("Show the plan", "Show every plan", "1.1"),
        ("- [ ] 1.2 Save the plan\n", "", "1.2"),
    ],
)
def test_scn_sto_14_the_store_changed_a_task(imported, capsys, before, after, say):
    land(imported)
    imported.store.commit({f"{CHANGE}/tasks.md": TASKS.replace(before, after)})
    assert_refused(imported, capsys, say)


def test_a_task_edited_here_is_not_ticked(imported, capsys):
    land(imported, edit=lambda text: text.replace("Show the plan", "Show nothing"))
    assert from_clone(imported) == 0
    out, err = capsys.readouterr()
    assert "+- [x] 1.1" not in out and "+- [x] 1.2" in out
    assert "1.1" in err


def test_a_second_return_ticks_only_what_is_new(imported, capsys):
    land(imported, done=("1.1",), archived=False)
    first = imported.tmp / "first.patch"
    assert from_clone(imported, "--output", str(first)) == 0
    imported.store.git("am", str(first))
    assert_refused(imported, capsys, "nothing to tick")
    land(imported, done=("1.2",))
    capsys.readouterr()
    assert from_clone(imported) == 0
    out = capsys.readouterr().out
    assert "+- [x] 1.2" in out and "+- [x] 1.1" not in out


def test_crlf_and_wrapped_tasks_keep_their_bytes(world, openspec):  # noqa: F811
    configure(world)
    tasks = (GATES + "\n" + WEB.replace("Show the plan", "Show the plan\n      on two lines")).replace("\n", "\r\n")
    world.change(tasks=tasks)
    assert take(world) == 0
    land(world, done=("1.1",), archived=False)
    patch = world.tmp / "p.patch"
    assert from_clone(world, "--output", str(patch)) == 0
    assert f"+- [x] 1.1 Show the plan (evidence: {LINK})\r\n".encode() in patch.read_bytes()


def test_push_sends_one_branch_to_the_remote_and_never_the_ref(imported, capsys):
    land(imported)
    bare = imported.publish()
    main_before = bare.git("rev-parse", "main")
    capsys.readouterr()
    assert give_back(imported, "--push") == 0
    out = capsys.readouterr().out
    assert BRANCH in out and "pull request" in out and REMOTE not in out
    assert bare.git("rev-parse", "main") == main_before
    assert bare.git("rev-parse", f"{BRANCH}^") == main_before
    assert f"- [x] 1.1 Show the plan (evidence: {LINK})" in bare.git("show", f"{BRANCH}:{CHANGE}/tasks.md")
    assert bare.git("log", "-1", "--format=%an", BRANCH) == "l4-bot"
    assert give_back(imported, "--push", evidence="abc1234") != 0  # the branch is there: never forced
    assert "exists" in capsys.readouterr().err


def test_push_is_not_allowed_with_a_local_clone(imported, capsys):
    land(imported)
    assert from_clone(imported, "--push") == 2
    assert "--push" in capsys.readouterr().err


@pytest.mark.parametrize("evidence", ["", "  ", "two\nlines", "x\x1b[0m", "a (evidence: b)", "y" * 501])
def test_the_evidence_is_one_short_line(imported, capsys, evidence):
    land(imported)
    assert from_clone(imported) == 0
    capsys.readouterr()
    assert give_back(imported, "--store-dir", str(imported.store.path), evidence=evidence) == 2


def test_a_secret_is_not_taken_as_evidence(imported, capsys):
    land(imported)
    secret = "glpat-" + "a" * 20
    assert give_back(imported, "--store-dir", str(imported.store.path), evidence=secret) == 2
    assert secret not in capsys.readouterr().err


@pytest.mark.parametrize("record", ["not json", "[]", json.dumps({"store": "other-plans"})])
def test_a_record_that_cannot_be_trusted_is_refused(imported, capsys, record):
    (imported.app.path / CHANGE / "store.json").write_text(record)
    merge(imported)
    assert_refused(imported, capsys, "store.json")


def test_a_change_that_was_not_imported_is_refused(world, capsys):
    configure(world)
    world.change()
    world.app.write({f"{CHANGE}/tasks.md": "- [x] 1.1 a\n"})
    merge(world)
    assert_refused(world, capsys, "store.json")
