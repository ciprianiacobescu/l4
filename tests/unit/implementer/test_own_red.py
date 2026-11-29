"""The own red tests of a task (L4-IMP-123, L4-IMP-124): `own_red.window`, `red_ids` and `own_tests`, pure functions
over a list of `LedgerEvent` and a git repository (answer-red-edit 2.1)."""

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

from l4.implementer.own_red import own_tests, red_ids, red_sha, red_sources, window
from l4.state.ledger import LedgerEvent
from l4.vcs.git import Git

from ..verifier._integrity_helpers import Repo, new_repo

STAMP = datetime(2026, 11, 29, tzinfo=UTC)
A1 = "tests.test_widget::test_a1"
A2 = "tests.test_widget::test_a2"
A3 = "tests.test_widget::test_a3"
A4 = "tests.test_widget::test_a4"
PLAIN = "def test_base():\n    assert 1\n"


def ev(seq: int, kind: str, **data: object) -> LedgerEvent:
    return LedgerEvent(STAMP, "r-20261129T0000Z-aaaa", "openspec:x", seq, kind, data)


def git_of(repo: Repo) -> Git:
    return Git(repo.path, environ=repo.environ)


def red_commit(repo: Repo, task: str = "A", *, base: str | None = None, text: str | None = None) -> str:
    """A red commit of `task` on the current branch (its first parent is the branch tip)."""
    repo.write({"tests/test_widget.py": text if text is not None else f"def test_{task.lower()}():\n    assert 0\n"})
    return repo.commit(f"red {task}", task=task, tdd="red")


def two_steps(repo: Repo, *, first_task: str = "A") -> tuple[list[LedgerEvent], str, str]:
    """Two red steps of task A on the branch of the repository, with their `task.red_ok` and `task.red_committed`."""
    base1 = repo.git("rev-parse", "HEAD").strip()
    red1 = red_commit(repo, first_task, text="def test_a1():\n    assert 0\n")
    base2 = red1
    red2 = red_commit(repo, first_task, text="def test_a1():\n    assert 0\n\n\ndef test_a4():\n    assert 0\n")
    events = [
        ev(1, "task.red_ok", task="A", base=base1, tests=[A1, A2]),
        ev(2, "task.red_committed", task="A", base=base1, sha=red1),
        ev(3, "task.red_ok", task="A", base=base2, tests=[A4]),
        ev(4, "task.red_committed", task="A", base=base2, sha=red2),
    ]
    return events, red1, red2


def seqs(found: list[LedgerEvent]) -> list[int]:
    return [e.seq for e in found]


# ---- window ----


def test_the_window_holds_every_red_step_of_the_task_since_the_last_done(tmp_path, git_environ):
    repo, _ = new_repo(tmp_path, git_environ, {"README.md": "x\n"})
    events, _, _ = two_steps(repo)
    assert seqs(window(events, "A", None, git=git_of(repo))) == [1, 3]


def test_a_task_done_ends_the_window(tmp_path, git_environ):  # SCN-IMP-660 case 1
    repo, _ = new_repo(tmp_path, git_environ, {"README.md": "x\n"})
    events, _, _ = two_steps(repo)
    events.insert(2, ev(10, "task.done", task="A"))
    assert seqs(window(events, "A", None, git=git_of(repo))) == [3]
    events.append(ev(11, "task.done", task="A"))
    assert window(events, "A", None, git=git_of(repo)) == []


def test_a_done_of_another_task_ends_nothing(tmp_path, git_environ):
    repo, _ = new_repo(tmp_path, git_environ, {"README.md": "x\n"})
    events, _, _ = two_steps(repo)
    events.insert(2, ev(10, "task.done", task="B"))
    assert seqs(window(events, "A", None, git=git_of(repo))) == [1, 3]


def test_a_reopening_that_names_the_task_ends_the_window(tmp_path, git_environ):  # SCN-IMP-660 case 2
    repo, _ = new_repo(tmp_path, git_environ, {"README.md": "x\n"})
    events, _, _ = two_steps(repo)
    events.insert(2, ev(10, "tasks.reopened", tasks=["A", "C"], stale_criteria=["1.2"]))
    assert seqs(window(events, "A", None, git=git_of(repo))) == [3]
    events[2] = ev(10, "tasks.reopened", tasks=["B"])
    assert seqs(window(events, "A", None, git=git_of(repo))) == [1, 3]


def test_a_retry_a_resume_and_a_restart_do_not_end_the_window(tmp_path, git_environ):  # SCN-IMP-670
    repo, _ = new_repo(tmp_path, git_environ, {"README.md": "x\n"})
    events, _, _ = two_steps(repo)
    for n, kind in enumerate(("unit.retried", "unit.resumed", "unit.restarted")):
        events.insert(2, ev(20 + n, kind))
    assert seqs(window(events, "A", None, git=git_of(repo))) == [1, 3]


def test_a_red_commit_that_is_not_an_ancestor_of_head_is_dropped(tmp_path, git_environ):  # SCN-IMP-660 case 3
    repo, _ = new_repo(tmp_path, git_environ, {"README.md": "x\n"})
    base = repo.git("rev-parse", "HEAD").strip()
    repo.git("checkout", "-q", "-b", "old")
    gone = red_commit(repo, "A", text="def test_a1():\n    assert 0\n")
    repo.git("checkout", "-q", "-b", "restarted", base)
    kept = red_commit(repo, "A", text="def test_a4():\n    assert 0\n")
    events = [
        ev(1, "task.red_ok", task="A", base=base, tests=[A1]),
        ev(2, "task.red_committed", task="A", base=base, sha=gone),
        ev(3, "task.red_ok", task="A", base=base, tests=[A4]),
        ev(4, "task.red_committed", task="A", base=base, sha=kept),
    ]
    assert seqs(window(events, "A", None, git=git_of(repo))) == [3]


def test_a_fix_unit_has_its_own_window(tmp_path, git_environ):  # SCN-IMP-660 case 4, SCN-IMP-676
    repo, _ = new_repo(tmp_path, git_environ, {"README.md": "x\n"})
    events, _, _ = two_steps(repo)
    fix = [ev(5, "task.red_ok", task="A", base="0" * 40, tests=[A3], fix_unit="A-fix-1")]
    git = git_of(repo)
    # the fix unit's step is no step of the unit's own task, and the unit's steps are none of the fix unit's
    assert seqs(window([*events, *fix], "A", None, git=git)) == [1, 3]
    assert window([*events, *fix], "A", "A-fix-1", git=git) == []  # no commit of it is an ancestor


def test_the_done_of_a_context_ends_that_context_only(tmp_path, git_environ):  # SCN-IMP-676
    repo, _ = new_repo(tmp_path, git_environ, {"README.md": "x\n"})
    events, red1, _ = two_steps(repo)
    fix_ok = ev(5, "task.red_ok", task="A", base=repo.git("rev-parse", f"{red1}~1").strip(), tests=[A3], fix_unit="F")
    fix_done = ev(6, "task.red_committed", task="A", base=fix_ok.data["base"], sha=red1, fix_unit="F")
    git = git_of(repo)
    base = [*events, fix_ok, fix_done]
    # the unit's own `task.done` (no fix_unit) ends the unit's window only
    own_done = [*base, ev(7, "task.done", task="A")]
    assert window(own_done, "A", None, git=git) == []
    assert seqs(window(own_done, "A", "F", git=git)) == [5]
    # the fix unit's `task.done` ends the fix unit's window only
    fix_closed = [*base, ev(7, "task.done", task="A", fix_unit="F")]
    assert seqs(window(fix_closed, "A", "F", git=git)) == []
    assert seqs(window(fix_closed, "A", None, git=git)) == [1, 3]


def test_a_reopening_never_ends_a_fix_units_window(tmp_path, git_environ):  # SCN-IMP-676
    repo, _ = new_repo(tmp_path, git_environ, {"README.md": "x\n"})
    base = repo.git("rev-parse", "HEAD").strip()
    red = red_commit(repo, "A")
    events = [
        ev(1, "task.red_ok", task="A", base=base, tests=[A1], fix_unit="F"),
        ev(2, "task.red_committed", task="A", base=base, sha=red, fix_unit="F"),
        ev(3, "tasks.reopened", tasks=["A"]),
        ev(4, "tasks.reopened", tasks=["A"], fix_unit="F"),
    ]
    assert seqs(window(events, "A", "F", git=git_of(repo))) == [1]


def test_a_criterion_edit_of_a_task_that_is_not_done_ends_no_window(tmp_path, git_environ):  # SCN-IMP-676
    repo, _ = new_repo(tmp_path, git_environ, {"README.md": "x\n"})
    events, _, _ = two_steps(repo)
    events.insert(2, ev(10, "spec.changed", tasks=["A"]))
    events.insert(3, ev(11, "tests.superseded", task="A", tests=[A2], criteria=["1.2"], reason="stale"))
    assert seqs(window(events, "A", None, git=git_of(repo))) == [1, 3]


def test_a_red_step_without_task_red_committed_is_found_by_its_trailers_and_first_parent(tmp_path, git_environ):
    repo, _ = new_repo(tmp_path, git_environ, {"README.md": "x\n"})
    base = repo.git("rev-parse", "HEAD").strip()
    red = red_commit(repo, "A")  # the run ended before it wrote `task.red_committed`
    events = [ev(1, "task.red_ok", task="A", base=base, tests=[A1])]
    git = git_of(repo)
    assert seqs(window(events, "A", None, git=git)) == [1]
    assert red_sha(git, events, events[0]) == red
    # another task's red commit on the same base is no commit of this step; nor is a green commit
    other = [ev(1, "task.red_ok", task="B", base=base, tests=[A1])]
    assert window(other, "B", None, git=git) == []
    only_green = [ev(1, "task.red_ok", task="A", base=red, tests=[A1])]
    repo.write({"src/x.py": "x = 1\n"})
    repo.commit("green", task="A", tdd="green")
    assert window(only_green, "A", None, git=git) == []


def test_a_red_step_whose_base_no_red_commit_has_as_first_parent_is_dropped(tmp_path, git_environ):
    repo, _ = new_repo(tmp_path, git_environ, {"README.md": "x\n"})
    red_commit(repo, "A")
    events = [ev(1, "task.red_ok", task="A", base="1" * 40, tests=[A1])]
    assert window(events, "A", None, git=git_of(repo)) == []


# ---- red_ids ----


def test_red_ids_fold_every_red_step_in_ledger_order():
    events = [ev(1, "task.red_ok", task="A", tests=[A1, A2]), ev(2, "task.red_ok", task="B", tests=[A3])]
    assert red_ids(events) == {A1: "A", A2: "A", A3: "B"}


def test_a_stale_record_removes_its_ids(tmp_path):  # SCN-IMP-668 case 5
    events = [
        ev(1, "task.red_ok", task="A", tests=[A1, A2]),
        ev(2, "tests.superseded", task="A", tests=[A1], criteria=["1.2"], reason="stale"),
    ]
    assert red_ids(events) == {A2: "A"}


def test_a_record_without_a_reason_removes_as_before():
    events = [
        ev(1, "task.red_ok", task="A", tests=[A1, A2]),
        ev(2, "tests.superseded", task="A", tests=[A1], criteria=["1.2"]),
    ]
    assert red_ids(events) == {A2: "A"}


def test_a_removed_record_removes_its_ids():  # SCN-IMP-672
    events = [
        ev(1, "task.red_ok", task="A", tests=[A1, A2]),
        ev(2, "tests.superseded", task="A", tests=[A2], criteria=[], reason="removed"),
    ]
    assert red_ids(events) == {A1: "A"}


def test_a_named_by_task_record_removes_nothing():
    events = [
        ev(1, "task.red_ok", task="A", tests=[A1]),
        ev(2, "tests.superseded", task="B", tests=[A1], criteria=[], reason="named_by_task", source="plan:p@abc"),
    ]
    assert red_ids(events) == {A1: "A"}


def test_an_answer_record_removes_its_vanished_ids_and_none_of_its_tests():  # SCN-IMP-668 case 6, SCN-IMP-673
    events = [
        ev(1, "task.red_ok", task="A", tests=[A1, A2]),
        ev(2, "tests.superseded", task="A", tests=[A2], vanished=[A1], criteria=[], reason="answer", question="Q-001"),
    ]
    assert red_ids(events) == {A2: "A"}
    no_vanished = [events[0], ev(2, "tests.superseded", task="A", tests=[A1, A2], criteria=[], reason="answer")]
    assert red_ids(no_vanished) == {A1: "A", A2: "A"}


def test_a_later_red_ok_adds_a_removed_id_again():
    events = [
        ev(1, "task.red_ok", task="A", tests=[A1, A2]),
        ev(2, "tests.superseded", task="A", tests=[A1], criteria=[], reason="stale"),
        ev(3, "task.red_ok", task="A", tests=[A1]),
    ]
    assert red_ids(events) == {A1: "A", A2: "A"}


def test_a_subtest_is_its_test():
    events = [
        ev(1, "task.red_ok", task="A", tests=[f"{A1} (i=1)"]),
        ev(2, "tests.superseded", task="A", tests=[f"{A1} (i=2)"], criteria=[], reason="stale"),
    ]
    assert red_ids(events) == {}


def test_a_record_of_another_task_removes_too():
    events = [
        ev(1, "task.red_ok", task="A", tests=[A1]),
        ev(2, "tests.superseded", task="B", tests=[A1], criteria=[], reason="stale"),
    ]
    assert red_ids(events) == {}


def test_only_the_red_steps_of_the_window_count_but_every_record_does(tmp_path, git_environ):
    repo, _ = new_repo(tmp_path, git_environ, {"README.md": "x\n"})
    events, _, _ = two_steps(repo)
    events.insert(2, ev(10, "task.done", task="A"))  # the first step is outside the window
    events.append(ev(11, "tests.superseded", task="A", tests=[A4], criteria=[], reason="stale"))
    found = window(events, "A", None, git=git_of(repo))
    assert seqs(found) == [3]
    assert red_ids(events, within=found) == {}  # the step of the window was superseded
    assert red_ids(events) == {A1: "A", A2: "A"}  # without a window every step counts, as the verifier folds them
    assert red_sources(events, within=found) == {}


def test_red_sources_name_the_step_that_listed_each_id(tmp_path, git_environ):
    repo, _ = new_repo(tmp_path, git_environ, {"README.md": "x\n"})
    events, _, _ = two_steps(repo)
    found = red_sources(events, within=window(events, "A", None, git=git_of(repo)))
    assert {i: e.seq for i, e in found.items()} == {A1: 1, A2: 1, A4: 3}


# ---- own_tests ----


BASE_FILES = {
    "README.md": "x\n",
    "tests/test_widget.py": (
        "class TestB:\n    def test_foo(self):\n        assert 1\n\n\ndef test_base():\n    assert 1\n"
    ),
}
OWN = (
    "class TestA:\n    def test_foo(self):\n        assert 0\n\n    def test_bar(self):\n        assert 0\n\n\n"
    "class TestB:\n    def test_foo(self):\n        assert 1\n\n\n"
    "def test_base():\n    assert 1\n\n\n"
    "def test_own():\n    assert 0\n\n\n"
    "def test_param():\n    assert 0\n"
)


def workbench_of(repo: Repo, events: list[LedgerEvent], *, base_branch: str = "main", fix_unit: str | None = None):
    return SimpleNamespace(
        git=git_of(repo), worktree=repo.path,
        cfg=SimpleNamespace(
            tdd=SimpleNamespace(test_globs=["tests/**", "**/test_*.*"]), forge=SimpleNamespace(base_branch=base_branch)
        ),
        event_context={"fix_unit": fix_unit} if fix_unit else {},
        events=events,
    )  # fmt: skip


def own_repo(tmp_path, git_environ, own_text: str = OWN):
    """The base on `main`; the unit's branch holds task A's red commit, whose events are returned."""
    repo, base = new_repo(tmp_path, git_environ, BASE_FILES)
    repo.git("checkout", "-q", "-b", "unit")
    repo.write({"tests/test_widget.py": own_text})
    red = repo.commit("red A", task="A", tdd="red")
    ids = [
        "tests.test_widget.TestA::test_foo",
        "tests.test_widget.TestA::test_bar",
        "tests.test_widget::test_own",
        "tests.test_widget::test_param[1]",
        "tests.test_widget::test_param[2]",
    ]
    events = [
        ev(1, "task.red_ok", task="A", base=base, tests=ids),
        ev(2, "task.red_committed", task="A", base=base, sha=red),
    ]
    return repo, events


TASK = SimpleNamespace(key="A")


def test_own_tests_are_the_red_ids_of_the_window_that_exist_at_head_and_not_at_the_base(tmp_path, git_environ):
    repo, events = own_repo(tmp_path, git_environ)
    found = own_tests(workbench_of(repo, events), TASK, events=events)
    assert found == (
        ("tests/test_widget.py", "TestA.test_bar"),
        ("tests/test_widget.py", "TestA.test_foo"),
        ("tests/test_widget.py", "test_own"),
        ("tests/test_widget.py", "test_param"),
    )


def test_a_test_of_another_class_with_the_same_function_name_is_a_base_test(tmp_path, git_environ):  # SCN-IMP-674
    repo, events = own_repo(tmp_path, git_environ)
    names = [name for _, name in own_tests(workbench_of(repo, events), TASK, events=events)]
    assert "TestA.test_foo" in names and "TestB.test_foo" not in names
    # even when an id of the window names the base's class
    events[0] = ev(1, "task.red_ok", task="A", base=events[0].data["base"], tests=["tests.test_widget.TestB::test_foo"])
    assert own_tests(workbench_of(repo, events), TASK, events=events) == ()


def test_a_test_that_the_base_holds_is_no_own_test(tmp_path, git_environ):
    repo, events = own_repo(tmp_path, git_environ)
    events[0] = ev(1, "task.red_ok", task="A", base=events[0].data["base"], tests=["tests.test_widget::test_base"])
    assert own_tests(workbench_of(repo, events), TASK, events=events) == ()


def test_a_test_that_is_gone_at_head_is_no_own_test(tmp_path, git_environ):
    repo, events = own_repo(tmp_path, git_environ, "def test_own():\n    assert 0\n")
    found = own_tests(workbench_of(repo, events), TASK, events=events)
    assert found == (("tests/test_widget.py", "test_own"),)


def test_without_a_base_commit_no_test_is_an_own_test(tmp_path, git_environ):
    repo, events = own_repo(tmp_path, git_environ)
    assert own_tests(workbench_of(repo, events, base_branch="nowhere"), TASK, events=events) == ()


def test_a_file_that_is_no_test_file_gives_none(tmp_path, git_environ):
    repo, events = own_repo(tmp_path, git_environ)
    wb = workbench_of(repo, events)
    wb.cfg.tdd.test_globs = ["other/**"]
    assert own_tests(wb, TASK, events=events) == ()


def test_a_test_of_another_language_is_none(tmp_path, git_environ):
    repo, events = own_repo(tmp_path, git_environ)
    events[0] = ev(
        1, "task.red_ok", task="A", base=events[0].data["base"], tests=["web/widget.test.ts::Widget renders"]
    )
    assert own_tests(workbench_of(repo, events), TASK, events=events) == ()


def test_tests_of_another_task_or_context_are_none(tmp_path, git_environ):  # SCN-IMP-660 case 4
    repo, events = own_repo(tmp_path, git_environ)
    wb = workbench_of(repo, events)
    assert own_tests(wb, SimpleNamespace(key="B"), events=events) == ()
    assert own_tests(workbench_of(repo, events, fix_unit="F"), TASK, events=events) == ()


def test_an_unparsable_file_gives_no_own_test(tmp_path, git_environ):
    repo, events = own_repo(tmp_path, git_environ, "def test_own(:\n")
    assert own_tests(workbench_of(repo, events), TASK, events=events) == ()


def test_a_window_that_a_done_closed_gives_none(tmp_path, git_environ):  # SCN-IMP-660 case 1
    repo, events = own_repo(tmp_path, git_environ)
    events.append(ev(3, "task.done", task="A"))
    assert own_tests(workbench_of(repo, events), TASK, events=events) == ()


def test_a_symlinked_test_file_is_no_own_test(tmp_path, git_environ):
    repo, events = own_repo(tmp_path, git_environ)
    wb = workbench_of(repo, events)
    link = Path(repo.path) / "tests" / "test_widget.py"
    link.unlink()
    link.symlink_to("../README.md")
    repo.git("add", "-A")
    repo.git("-c", "user.name=t", "-c", "user.email=t@x.invalid", "commit", "-q", "-m", "link")
    assert own_tests(wb, TASK, events=events) == ()
