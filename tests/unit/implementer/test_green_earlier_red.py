"""L4-IMP-124: green makes every red test of the task pass, not only the latest red step's (answer-red-edit 3.1).

The fold of the ids (`own_red.red_ids`, `tdd.required_red`) is tested over a ledger and a git repository; the rest runs
the bench: two red steps of one task, the first with a wrong test, then green."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from l4.agents.fake import Step
from l4.gates.hang import HungTest
from l4.gates.junit import TestCase, TestReport
from l4.gates.runner import GateResult, judge_test_gate
from l4.implementer.loop import _hung_frozen
from l4.implementer.tdd import (
    GreenOutcome,
    RedOutcome,
    _undiscriminating,
    green_failures,
    required_red,
    resume_red,
    run_green,
    run_red,
)
from l4.implementer.unfreeze import Grant, Unfreeze
from l4.specs.base import Task
from l4.state.ledger import read_ledger
from l4.verifier.ladder import _red_green

from ..verifier._integrity_helpers import new_repo
from ._own_red_helpers import A1, A2, A3, A4, ev, git_of, red_commit, two_steps
from .conftest import HEADER, KNOWN, KNOWN_TEST, STUB, TESTS, UNKNOWN_TEST, green_step, red_step, result

TASK = Task("1.1", "1.1", "1.1 Add `apply_discount`", False, " ", 0, 3, 3)
SHA = "0123456789abcdef0123456789abcdef01234567"
OTHER_SHA = "fedcba9876543210fedcba9876543210fedcba98"
HINT = (
    "if no change of the code can make an earlier test pass, report status blocked with a question that names its file"
)

KNOWN_ID = "tests.test_discount::test_known_code"
UNKNOWN_ID = "tests.test_discount::test_unknown_code"
MORE_ID = "tests.test_more::test_more_known"
WRONG = TESTS.replace("== 45.0", "== 99.0")  # the wrong test: `apply_discount(50.0, "SAVE10")` is 45.0
MORE = (
    HEADER + f'@pytest.mark.l4("{KNOWN}")\ndef test_more_known():\n    assert apply_discount(50.0, "SAVE10") == 45.0\n'
)
TEST_FILE = "tests/test_discount.py"


def report(**status: str) -> TestReport:
    return TestReport({i: TestCase(i, s) for i, s in status.items()})  # type: ignore[arg-type]


def gate(rep: TestReport | None) -> GateResult:
    return GateResult("test", "fail", "exit code 1", 1, Path("x.log"), rep)


# ---- the reason of a failing green ----


def test_a_task_with_one_red_step_is_judged_as_before():  # the one red step: today's text
    base = report(old="passed")
    failing = gate(report(old="passed", new="failed"))
    assert green_failures(base, ["new"], failing)[0] == "red tests still failing: new"
    assert green_failures(base, ["new"], failing, earlier={})[0] == "red tests still failing: new"
    mixed = gate(report(old="passed", new="failed", before="passed"))
    assert green_failures(base, ["new", "before"], mixed, earlier={"before": SHA})[0] == "red tests still failing: new"


def test_an_earlier_red_test_that_fails_names_its_step_and_the_way_out():  # SCN-IMP-665
    base = report(old="passed")
    failing = gate(report(old="passed", new="passed", a="failed", b="failed"))
    why = green_failures(base, ["new", "a", "b"], failing, earlier={"a": SHA, "b": SHA})
    assert why[0] == (
        f"red tests still failing: a, b; written by an earlier red step of this task (red commit {SHA[:10]}): a, b; "
        f"{HINT}"
    )
    assert why[1] == ["a", "b"] and why.regressed == ()


def test_the_latest_steps_failure_and_an_earlier_one_are_both_listed():
    failing = gate(report(new="failed", a="failed"))
    why = green_failures(report(), ["new", "a"], failing, earlier={"a": SHA})
    assert why[0] == (
        f"red tests still failing: a, new; written by an earlier red step of this task (red commit {SHA[:10]}): a; "
        f"{HINT}"
    )


def test_earlier_steps_of_two_red_commits_name_both():
    failing = gate(report(a="failed", b="failed"))
    why = green_failures(report(), ["a", "b"], failing, earlier={"a": SHA, "b": OTHER_SHA})
    assert f"(red commits {SHA[:10]}, {OTHER_SHA[:10]}): a, b; {HINT}" in why[0]


def test_an_earlier_red_test_that_the_report_lacks_fails_like_any_other():
    why = green_failures(report(), ["a"], gate(report(x="passed")), earlier={"a": SHA})
    assert why[0].startswith("red tests still failing: a; written by an earlier red step")


# ---- the ids green requires: the window, the drop ----


def wb_of(repo):
    return SimpleNamespace(git=git_of(repo), event_context={}, worktree=repo.path)


def required(repo, events, new_ids, held, *, fix_unit=None, task="A"):
    wb = wb_of(repo)
    wb.event_context = {"fix_unit": fix_unit} if fix_unit else {}
    return required_red(
        wb, SimpleNamespace(key=task), frozenset(new_ids), report(**dict.fromkeys(held, "failed")), events=events
    )


@pytest.fixture
def steps(tmp_path, git_environ):
    repo, _ = new_repo(tmp_path, git_environ, {"README.md": "x\n"})
    events, red1, red2 = two_steps(repo)
    return SimpleNamespace(repo=repo, events=events, red1=red1, red2=red2)


def test_every_red_id_of_the_window_is_required_and_the_earlier_ones_name_their_commit(steps):  # SCN-IMP-665
    found = required(steps.repo, steps.events, {A4}, {A1, A2, A4})
    assert found.ids == {A1, A2, A4}
    assert found.earlier == {A1: steps.red1, A2: steps.red1}
    assert found.dropped == ()


FILE = "tests/test_widget.py"


def three(keep=(1, 2, 3), tail: str = "") -> str:
    return "".join(f"def test_a{i}():\n    assert 0\n\n\n" for i in keep) + tail


def widget_unit(tmp_path, git_environ, *, root: str = "", base_files: dict[str, str] | None = None):
    """Task A's red step (a harness commit) wrote test_a1..3 in `<root>tests/test_widget.py`; returns the repository,
    the file's path and the events."""
    repo, base = new_repo(tmp_path, git_environ, base_files or {"README.md": "x\n"})
    path = root + FILE
    repo.write({path: three() if path not in (base_files or {}) else (base_files or {})[path] + three()})
    red1 = repo.commit("red A", task="A", tdd="red")
    events = [
        ev(1, "task.red_ok", task="A", base=base, tests=[A1, A2, A3]),
        ev(2, "task.red_committed", task="A", base=base, sha=red1),
    ]
    return repo, path, events


def test_an_earlier_id_that_a_person_removed_is_dropped(tmp_path, git_environ):  # SCN-IMP-666
    repo, path, events = widget_unit(tmp_path, git_environ)
    repo.write({path: three((1, 3))})
    repo.commit_as_human("a person removes test_a2")
    found = required(repo, events, {A4}, {A1, A3, A4})
    assert found.ids == {A1, A3, A4} and found.dropped == (A2,)


def test_a_test_that_a_harness_step_removed_stays_required_after_a_person_edits_the_file(tmp_path, git_environ):
    repo, path, events = widget_unit(tmp_path, git_environ)  # review case 1
    repo.write({path: three((1, 3))})
    repo.commit("red A again", task="A", tdd="red")  # the harness removes test_a2
    repo.write({path: three((1, 3), tail="# a person's note\n")})
    repo.commit_as_human("a person edits the file for another reason")
    found = required(repo, events, {A4}, {A1, A3, A4})
    assert A2 in found.ids and found.dropped == ()


def test_a_removal_by_a_person_stays_theirs_when_the_harness_touches_the_file_later(tmp_path, git_environ):
    repo, path, events = widget_unit(tmp_path, git_environ)  # review case 2
    repo.write({path: three((1, 3))})
    repo.commit_as_human("a person removes test_a2")
    repo.write({path: three((1, 3), tail="# the harness merges the base\n")})
    repo.commit("harness touches the file", task="A", tdd="red")
    found = required(repo, events, {A4}, {A1, A3, A4})
    assert found.dropped == (A2,) and A2 not in found.ids


def test_a_persons_merge_of_the_base_after_a_harness_removal_does_not_make_it_theirs(tmp_path, git_environ):
    base_file = {FILE: "# top\n\n\ndef test_base():\n    assert 1\n\n\n", "README.md": "x\n"}  # review case 3
    repo, path, events = widget_unit(tmp_path, git_environ, base_files=base_file)
    main = repo.git("rev-parse", "--abbrev-ref", "HEAD").strip()
    base = events[0].data["base"]
    repo.git("checkout", "-q", "-b", "side", base)
    repo.write({path: "# top, edited on the base\n\n\ndef test_base():\n    assert 1\n\n\n"})
    repo.commit_as_human("the base moves its first line")
    repo.git("checkout", "-q", main)
    text = (repo.path / path).read_text().replace("def test_a2():\n    assert 0\n\n\n", "")
    repo.write({path: text})
    repo.commit("the harness removes test_a2", task="A", tdd="red")
    repo.git("merge", "--no-edit", "-q", "side")  # a person's merge, made after the harness removal
    found = required(repo, events, {A4}, {A1, A3, A4})
    assert A2 in found.ids and found.dropped == ()


def test_a_test_that_still_exists_is_never_dropped_even_when_the_report_lacks_it(tmp_path, git_environ):
    repo, path, events = widget_unit(tmp_path, git_environ)  # review case 4
    skipped = three().replace("def test_a2", "@pytest.mark.skip\ndef test_a2")
    repo.write({path: "import pytest\n\n\n" + skipped})
    repo.commit_as_human("a person skips test_a2")
    found = required(repo, events, {A4}, {A1, A3, A4})
    assert A2 in found.ids and found.dropped == ()


def test_a_file_that_nobody_touched_since_the_red_commit_keeps_the_ids_required(tmp_path, git_environ):
    repo, path, events = widget_unit(tmp_path, git_environ)
    found = required(repo, events, {A4}, {A4})  # not collected, not run: nobody removed them
    assert found.ids == {A1, A2, A3, A4} and found.dropped == ()


def sub(tmp_path, name: str):
    folder = tmp_path / name
    folder.mkdir()
    return folder


def churn(repo, path: str, times: int) -> None:
    for n in range(times):
        repo.write({path: three(tail=f"# note {n}\n")})
        repo.commit_as_human(f"note {n}")


def test_the_walk_is_capped_and_fails_closed(tmp_path, git_environ):
    repo, path, events = widget_unit(tmp_path, git_environ)
    churn(repo, path, 50)  # fifty commits that keep the test
    repo.write({path: three((1, 3))})
    repo.commit_as_human("a person removes test_a2, the 52nd commit that touches the file")
    found = required(repo, events, {A4}, {A1, A3, A4})
    assert A2 in found.ids and found.dropped == ()


def test_a_removal_within_the_cap_is_found(tmp_path, git_environ):
    repo, path, events = widget_unit(tmp_path, git_environ)
    churn(repo, path, 49)
    repo.write({path: three((1, 3))})
    repo.commit_as_human("a person removes test_a2, the 50th commit that touches the file")
    found = required(repo, events, {A4}, {A1, A3, A4})
    assert found.dropped == (A2,)


def test_a_file_that_a_person_renamed_is_gone_at_that_commit_and_the_ids_are_dropped(tmp_path, git_environ):
    repo, path, events = widget_unit(tmp_path, git_environ)
    repo.git("mv", path, "tests/test_renamed.py")
    repo.commit_as_human("a person renames the file")
    found = required(repo, events, {A4}, {A4})
    assert found.dropped == (A1, A2, A3)


def test_a_file_that_does_not_parse_at_the_removing_commit_fails_closed(tmp_path, git_environ):
    repo, path, events = widget_unit(tmp_path, git_environ)
    repo.write({path: "def test_a1(:\n"})
    repo.commit_as_human("a person breaks the file")
    found = required(repo, events, {A4}, {A4})
    assert A2 in found.ids and found.dropped == ()


def test_a_python_id_below_a_test_root_is_not_resolved_and_stays_required(tmp_path, git_environ):
    """`test_locate.file_of_id`, the resolver of the harness, finds a dotted Python module only from the root of the
    repository (its step 4 compares the end of a path that has no `.py`): an id `tests.test_widget::...` of a file
    `services/api/tests/test_widget.py` has no file, so the id stays required even after a person removed the test."""
    repo, path, events = widget_unit(tmp_path, git_environ, root="services/api/")
    repo.write({path: three((1, 3))})
    repo.commit_as_human("a person removes test_a2")
    found = required(repo, events, {A4}, {A1, A3, A4})
    assert A2 in found.ids and found.dropped == ()


def test_an_id_of_another_language_is_found_below_a_test_root(tmp_path, git_environ):
    """The id of another language names its file by a path of the repository, below any root (`file_of_id`, step 1)."""
    deep = "services/web/tests/widget.test.ts"
    repo, base = new_repo(tmp_path, git_environ, {"README.md": "x\n"})
    repo.write({deep: TS_TEXT})
    red1 = repo.commit("red A", task="A", tdd="red")
    wrong = f"{deep}::wrong"
    events = [
        ev(1, "task.red_ok", task="A", base=base, tests=[wrong]),
        ev(2, "task.red_committed", task="A", base=base, sha=red1),
    ]
    repo.delete(deep)
    repo.commit_as_human("a person deletes it")
    assert required(repo, events, {A4}, {A4}).dropped == (wrong,)


def test_an_id_whose_file_cannot_be_found_stays_required(tmp_path, git_environ):
    repo, path, events = widget_unit(tmp_path, git_environ)
    repo.delete(path)
    repo.commit_as_human("a person deletes the file")
    events[0].data["tests"].append("nowhere.module::test_x")
    found = required(repo, events, {A4}, {A4})
    assert "nowhere.module::test_x" in found.ids and found.dropped == (A1, A2, A3)


TS = "tests/widget.test.ts"
TS_ID = f"{TS}::wrong"
TS_TEXT = "it('wrong', () => expect(1).toBe(2))\nit('other', () => expect(1).toBe(1))\n"


def ts_unit(tmp_path, git_environ):
    """A TypeScript earlier red test of task A, written by a harness red commit; returns the repo and the events."""
    repo, base = new_repo(tmp_path, git_environ, {"README.md": "x\n"})
    repo.write({TS: TS_TEXT})
    red1 = repo.commit("red A", task="A", tdd="red")
    events = [
        ev(1, "task.red_ok", task="A", base=base, tests=[TS_ID]),
        ev(2, "task.red_committed", task="A", base=base, sha=red1),
    ]
    return repo, events


def test_a_non_python_earlier_test_that_a_harness_step_deleted_stays_required(tmp_path, git_environ):
    repo, events = ts_unit(tmp_path, git_environ)
    repo.delete(TS)
    repo.commit("red A again", task="A", tdd="red")
    found = required(repo, events, {A4}, {A4})
    assert TS_ID in found.ids and found.dropped == ()


def test_a_non_python_earlier_test_that_a_person_deleted_is_dropped(tmp_path, git_environ):
    repo, events = ts_unit(tmp_path, git_environ)
    repo.delete(TS)
    repo.commit_as_human("a person deletes it")
    found = required(repo, events, {A4}, {A4})
    assert TS_ID not in found.ids and found.dropped == (TS_ID,)


def test_a_non_python_test_whose_title_a_person_removed_from_its_file_is_dropped(tmp_path, git_environ):
    repo, events = ts_unit(tmp_path, git_environ)
    repo.write({TS: "it('other', () => expect(1).toBe(1))\n"})
    repo.commit_as_human("a person removes the test")
    assert required(repo, events, {A4}, {A4}).dropped == (TS_ID,)
    kept, kept_events = ts_unit(sub(tmp_path, "k"), git_environ)
    kept.write({TS: TS_TEXT + "// a person's note\n"})
    kept.commit_as_human("a person edits the file")
    again = required(kept, kept_events, {A4}, {A4})
    assert TS_ID in again.ids and again.dropped == ()


def test_the_latest_steps_ids_are_never_dropped(steps):
    found = required(steps.repo, steps.events, {A4}, {A1, A2})
    assert found.ids == {A1, A2, A4} and found.dropped == ()


def test_a_task_that_is_done_or_reopened_does_not_require_the_steps_before(steps):  # SCN-IMP-668 cases 1 and 2
    steps.events.insert(2, ev(10, "task.done", task="A"))
    assert required(steps.repo, steps.events, {A4}, {A1, A2, A4}).ids == {A4}
    steps.events[2] = ev(10, "tasks.reopened", tasks=["A"])
    assert required(steps.repo, steps.events, {A4}, {A1, A2, A4}).ids == {A4}


def test_a_red_commit_that_is_not_an_ancestor_is_not_required(tmp_path, git_environ):  # SCN-IMP-668 case 3
    repo, base = new_repo(tmp_path, git_environ, {"README.md": "x\n"})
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
    assert required(repo, events, {A4}, {A1, A4}).ids == {A4}


def test_a_step_in_another_fix_unit_is_not_required(steps):  # SCN-IMP-668 case 4
    for event in steps.events[:2]:
        event.data["fix_unit"] = "F"  # type: ignore[index]
    assert required(steps.repo, steps.events, {A4}, {A1, A2, A4}).ids == {A4}


def test_a_stale_record_releases_its_ids_and_an_answer_record_does_not(steps):  # SCN-IMP-668 cases 5 and 6
    stale = ev(10, "tests.superseded", task="A", tests=[A1, A2], criteria=["1.2"], reason="stale")
    steps.events.insert(2, stale)
    assert required(steps.repo, steps.events, {A4}, {A1, A2, A4}).ids == {A4}
    steps.events[2] = ev(10, "tests.superseded", task="A", tests=[A1, A2], criteria=[], reason="answer", vanished=[])
    assert required(steps.repo, steps.events, {A4}, {A1, A2, A4}).ids == {A1, A2, A4}


def test_a_removed_record_releases_its_id_and_a_vanished_id_is_released(steps):  # SCN-IMP-672, SCN-IMP-673
    steps.events.append(ev(10, "tests.superseded", task="A", tests=[A2], criteria=[], reason="removed"))
    assert required(steps.repo, steps.events, {A4}, {A1, A2, A4}).ids == {A1, A4}
    steps.events[-1] = ev(10, "tests.superseded", task="A", tests=[A3], criteria=[], reason="answer", vanished=[A1])
    found = required(steps.repo, steps.events, {A4}, {A1, A2, A4})
    assert found.ids == {A2, A4} and found.dropped == ()


def test_a_retry_a_resume_and_a_restart_do_not_end_the_window(steps):  # SCN-IMP-670
    for n, kind in enumerate(("unit.retried", "unit.resumed", "unit.restarted")):
        steps.events.insert(2, ev(20 + n, kind))
    assert required(steps.repo, steps.events, {A4}, {A1, A2, A4}).ids == {A1, A2, A4}


def test_a_window_ends_in_its_own_context(steps):  # SCN-IMP-676
    base = steps.repo.git("rev-parse", f"{steps.red1}~1").strip()
    fix = [
        ev(5, "task.red_ok", task="A", base=base, tests=[A3], fix_unit="F"),
        ev(6, "task.red_committed", task="A", base=base, sha=steps.red1, fix_unit="F"),
    ]
    both = [*steps.events, *fix]
    own_done = [*both, ev(7, "task.done", task="A")]
    assert required(steps.repo, own_done, {A3}, {A3}, fix_unit="F").ids == {A3}  # the unit's done ends its own window
    assert required(steps.repo, own_done, {A4}, {A1, A2, A4}).ids == {A4}
    fix_done = [*both, ev(7, "task.done", task="A", fix_unit="F")]
    assert required(steps.repo, fix_done, {A4}, {A1, A2, A4}).ids == {A1, A2, A4}
    assert required(steps.repo, fix_done, {A3}, {A3}, fix_unit="F").ids == {A3}
    edit = [*both, ev(7, "spec.changed", tasks=["B"])]  # a criterion edit of a task that is not done ends no window
    assert required(steps.repo, edit, {A4}, {A1, A2, A4}).ids == {A1, A2, A4}


def test_the_old_ids_of_a_changed_parametrisation_are_not_expected_by_the_verifier():  # SCN-IMP-673
    old, new = "tests.test_widget::test_a1[old]", "tests.test_widget::test_a1[new]"
    events = [
        ev(1, "task.red_ok", task="A", tests=[old, A2]),
        ev(
            2,
            "tests.superseded",
            task="A",
            tests=[new, A2],
            vanished=[old],
            criteria=[],
            reason="answer",
            question="Q-001",
            base="b" * 40,
        ),
        ev(3, "task.red_ok", task="A", tests=[new, A2]),
    ]
    expected = set(_red_green(events))
    assert expected == {new, A2}  # the corrected ids stay expected, the old one is not
    assert judge_test_gate(0, report(**{new: "passed", A2: "passed"}), expected) == (True, "")
    without = set(_red_green([events[0], events[2]]))  # no record: `expected tests missing`
    ok, why = judge_test_gate(0, report(**{new: "passed", A2: "passed"}), without)
    assert not ok and "expected tests missing" in why and old in why


# ---- the bench: two red steps of one task, then green ----


def wrong_first() -> Step:
    return Step(
        writes={TEST_FILE: WRONG, "src/pytdd/pricing.py": STUB},
        structured=result("red", tests_added=[f"{TEST_FILE}::test_known_code"], criteria_ids=[KNOWN]),
    )


def second_red() -> Step:
    return Step(writes={"tests/test_more.py": MORE}, structured=result("red", criteria_ids=[KNOWN]))


def two_reds(make_bench, first: Step, *rest: Step):
    bench = make_bench([first, second_red(), *rest])
    red1 = run_red(bench.wb, TASK, attempt=1)
    assert red1.status == "ok", red1.reason
    return bench, red1


def second(bench):
    red = run_red(bench.wb, TASK, attempt=2)
    assert red.status == "ok", red.reason
    return red


def person_commit(wb, path: str, text: str) -> None:
    (wb.worktree / path).write_text(text)
    wb.git.run("add", path)
    wb.git.run("-c", "user.name=t", "-c", "user.email=t@x.invalid", "commit", "-q", "-m", "a person's edit")


@pytest.mark.parametrize("between", [(), ("unit.retried", "unit.resumed", "unit.restarted")])
def test_green_fails_while_an_earlier_red_test_of_the_task_fails(make_bench, between):  # SCN-IMP-665, SCN-IMP-670
    bench, red1 = two_reds(make_bench, wrong_first(), green_step())
    for kind in between:
        bench.wb.emit(kind)
    red = second(bench)
    assert red.new_ids == {MORE_ID}
    assert red.required == {KNOWN_ID, UNKNOWN_ID, MORE_ID}
    assert red.earlier == {KNOWN_ID: red1.sha, UNKNOWN_ID: red1.sha}
    done = run_green(bench.wb, TASK, red, attempt=1)
    assert done.status == "failed"
    assert done.reason == (
        f"red tests still failing: {KNOWN_ID}; written by an earlier red step of this task (red commit "
        f"{red1.sha[:10]}): {KNOWN_ID}; {HINT}"
    )
    assert bench.wb.head() == red.sha and bench.events("task.done") == []
    [recorded] = bench.events("task.earlier_red")
    assert recorded["task"] == "1.1" and recorded["attempt"] == 1 and recorded["dropped"] == []
    assert recorded["tests"] == sorted([KNOWN_ID, UNKNOWN_ID])
    assert bench.events("tests.superseded") == []


def test_green_passes_when_every_red_test_of_the_task_passes(make_bench):
    bench, red1 = two_reds(make_bench, red_step(), green_step())
    red = second(bench)
    assert red.required == {KNOWN_ID, UNKNOWN_ID, MORE_ID}
    done = run_green(bench.wb, TASK, red, attempt=1)
    assert done.status == "ok", done.reason
    [recorded] = bench.events("task.earlier_red")
    assert recorded["tests"] == [KNOWN_ID, UNKNOWN_ID] and recorded["dropped"] == []


def test_a_task_with_one_red_step_records_no_earlier_red(make_bench):
    bench = make_bench([red_step(), green_step()])
    red = run_red(bench.wb, TASK, attempt=1)
    assert red.required == red.new_ids and red.earlier == {}
    assert run_green(bench.wb, TASK, red, attempt=1).status == "ok"
    assert bench.events("task.earlier_red") == []


def test_a_test_a_person_removed_is_dropped_named_and_recorded_once(make_bench):  # SCN-IMP-666, SCN-IMP-672
    bench, red1 = two_reds(make_bench, red_step(), Step(structured=result("green")), green_step())
    person_commit(bench.wb, TEST_FILE, HEADER + KNOWN_TEST)  # test_unknown_code is gone
    red = second(bench)
    assert red.required == {KNOWN_ID, MORE_ID} and red.dropped == (UNKNOWN_ID,)
    first = run_green(bench.wb, TASK, red, attempt=1)  # the lazy step: the red tests still fail
    assert first.status == "failed" and first.reason.startswith("red tests still failing: ")
    assert UNKNOWN_ID not in first.reason
    second_try = run_green(bench.wb, TASK, red, attempt=2)
    assert second_try.status == "ok", second_try.reason
    removed = [e for e in bench.events("tests.superseded") if e["reason"] == "removed"]
    assert len(removed) == 1 and removed[0]["tests"] == [UNKNOWN_ID] and removed[0]["task"] == "1.1"
    assert removed[0]["criteria"] == []
    earlier = bench.events("task.earlier_red")
    assert [e["attempt"] for e in earlier] == [1, 2]
    assert all(e["dropped"] == [{"id": UNKNOWN_ID, "why": "no longer exists"}] for e in earlier)
    # the verifier does not expect the removed test, and the test gate of step 3 does not fail for it
    expected = set(_red_green(read_ledger(bench.wb.ref.path).events))
    assert expected == {KNOWN_ID, MORE_ID}
    assert judge_test_gate(0, report(**{KNOWN_ID: "passed", MORE_ID: "passed"}), expected) == (True, "")


def test_a_test_that_the_red_step_itself_moved_stays_required(make_bench):  # decision 1 of the review: no laundering
    moved = Step(  # the same definition in a file that is never collected: a move (L4-IMP-047), the old id is gone
        writes={
            TEST_FILE: HEADER + KNOWN_TEST,
            "tests/moved_cases.py": HEADER + UNKNOWN_TEST,
            "tests/test_more.py": MORE,
        },
        structured=result("red", criteria_ids=[KNOWN]),
    )
    bench = make_bench([red_step(), moved, green_step()])
    red1 = run_red(bench.wb, TASK, attempt=1)
    assert red1.status == "ok", red1.reason
    red = run_red(bench.wb, TASK, attempt=2)
    assert red.status == "ok", red.reason
    assert red.dropped == () and UNKNOWN_ID in red.required  # only a person's commit releases an id
    assert red.earlier[UNKNOWN_ID] == red1.sha
    done = run_green(bench.wb, TASK, red, attempt=1)
    assert done.status == "failed" and done.reason.startswith("red tests still failing: ")
    assert UNKNOWN_ID in done.reason and f"red commit {red1.sha[:10]}" in done.reason
    assert [e for e in bench.events("tests.superseded") if e["reason"] == "removed"] == []


def test_a_resumed_red_requires_the_same_ids_and_holds_none_in_its_base(make_bench):  # SCN-IMP-667
    bench, red1 = two_reds(make_bench, wrong_first())
    red = second(bench)
    resumed = resume_red(bench.wb, TASK)
    assert resumed is not None and resumed.sha == red.sha
    assert resumed.required == red.required == {KNOWN_ID, UNKNOWN_ID, MORE_ID}
    assert resumed.earlier == red.earlier
    assert resumed.new_ids == {MORE_ID}
    assert resumed.base_report is not None and not set(resumed.base_report.tests) & resumed.required
    assert resumed.dropped == ()


def test_a_resumed_red_drops_an_earlier_id_that_its_report_lacks(make_bench):  # SCN-IMP-666, SCN-IMP-667
    bench, red1 = two_reds(make_bench, wrong_first(), green_step())
    person_commit(bench.wb, TEST_FILE, HEADER + KNOWN_TEST.replace("== 45.0", "== 99.0"))
    red = second(bench)
    resumed = resume_red(bench.wb, TASK)
    assert resumed is not None
    assert resumed.required == {KNOWN_ID, MORE_ID} and resumed.dropped == (UNKNOWN_ID,)
    done = run_green(bench.wb, TASK, resumed, attempt=1)
    assert done.status == "failed" and f"red commit {red1.sha[:10]}): {KNOWN_ID}; " in done.reason
    assert [e["tests"] for e in bench.events("tests.superseded")] == [[UNKNOWN_ID]]
    assert red.required == resumed.required


def test_the_corrected_test_of_an_earlier_step_is_judged_against_the_red_commits_code(make_bench):  # SCN-IMP-669
    bench, red1 = two_reds(make_bench, wrong_first())
    red = second(bench)
    (bench.wb.worktree / TEST_FILE).write_text(HEADER + "def test_known_code():\n    assert True\n")
    unfreeze = Unfreeze((Grant("Q-001", "abc", (TEST_FILE,)),))
    why, held = _undiscriminating(bench.wb, red, unfreeze, None, TASK)
    assert held is None
    assert why.startswith("the corrected test no longer discriminates: ") and KNOWN_ID in why


def test_a_frozen_test_of_an_earlier_step_that_hangs_is_the_owners_to_edit(make_bench):
    bench, red1 = two_reds(make_bench, wrong_first())
    red = second(bench)
    assert TEST_FILE not in red.manifest.files  # the second step wrote a file of its own
    done = GreenOutcome("failed", "hung", hung=(HungTest(KNOWN_ID, "frame"), HungTest(MORE_ID, "frame")))
    assert _hung_frozen(bench.wb, red, done) == [KNOWN_ID, MORE_ID]
    alone = RedOutcome("ok", manifest=red.manifest, new_ids=red.new_ids, required=frozenset({MORE_ID}))
    assert _hung_frozen(bench.wb, alone, done) == [MORE_ID]  # a test that is no red test of the task is not frozen's
