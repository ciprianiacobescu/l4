"""L4-VER-032 (amendment): a `tests.superseded{reason: "answer"}` record (a red step corrected its own task's earlier
tests in place, because a person's answer allowed it, L4-IMP-123) exempts those tests only for the red commit whose
first parent is the record's `base`, matched by qualified name (answer-red-edit 4.1).

The bench of `test_integrity_superseded.py`: a throw-away repository, harness commits and the ledger events."""

from l4.verifier.base_tests import split_allowed
from l4.verifier.integrity import check_tests
from l4.verifier.ladder import _red_green

from ._integrity_helpers import UNIT, event, new_repo, task

IDS = [f"tests.test_widget::test_a{i}" for i in (1, 2, 3)]


def widget(value: int, *, names=(1, 2, 3), extra: str = "") -> str:
    return "".join(f"def test_a{i}():\n    assert {value} == 0\n\n\n" for i in names) + extra


def corrected_unit(tmp_path, git_environ, *, base_files=None):
    """The base, red 1 (task 1.1 wrote test_a1..3, wrong), red 2 (task 1.1 corrected them): returns the repository and
    the shas `(base, red1, red2)`, with the `task.red_ok` events of both steps in the ledger."""
    repo, base = new_repo(tmp_path, git_environ, base_files)
    repo.write({"tests/test_widget.py": widget(8)})
    red1 = repo.commit("red 1", task="1.1", tdd="red")
    repo.write({"tests/test_widget.py": widget(9)})
    red2 = repo.commit("red 2", task="1.1", tdd="red")
    repo.events += [
        event("task.red_ok", 1, task="1.1", base=base, tests=list(IDS)),
        event("task.red_ok", 3, task="1.1", base=red1, tests=list(IDS)),
    ]
    return repo, base, red1, red2


def record(repo, *, base: str, seq: int = 2, tests=IDS, vanished=(), question: str = "Q-002") -> None:
    repo.events.append(
        event(
            "tests.superseded", seq, task="1.1", tests=list(tests), criteria=[], reason="answer", question=question,
            answer_sha256="a" * 64, base=base, vanished=list(vanished), language="python",
        )
    )  # fmt: skip


def ctx_of(repo, base: str, head: str):
    return repo.context(base, head, tasks=[(UNIT, task("1.1"))])


def test_a_record_allows_the_correction_and_the_summary_lists_it(tmp_path, git_environ):  # SCN-VER-432
    repo, base, red1, red2 = corrected_unit(tmp_path, git_environ)
    record(repo, base=red1)
    out = check_tests(ctx_of(repo, base, red2))
    assert out.findings == []
    assert "changed in place, allowed by a person's answer (Q-002): " + ", ".join(IDS) in out.note
    assert "superseded by a changed criterion" not in out.note
    assert set(_red_green(repo.events)) == set(IDS)  # the three ids stay among the tests the verifier expects


def test_the_ids_of_the_record_are_not_vanished_ones(tmp_path, git_environ):  # SCN-VER-432, SCN-IMP-673
    repo, base, red1, red2 = corrected_unit(tmp_path, git_environ)
    old = "tests.test_widget::test_a1[old]"
    repo.events[0].data["tests"].append(old)
    record(repo, base=red1, vanished=[old])
    assert old not in _red_green(repo.events) and set(IDS) <= set(_red_green(repo.events))


def test_split_allowed_lists_a_recorded_id_with_the_answer(tmp_path, git_environ):  # SCN-VER-432
    """`check_base_tests` runs the base's version of the test files and offers `split_allowed` the base report's failing
    and not-run ids: these tests are not in the base, so they are probably never its candidates [I]; the function is
    called directly with one of them."""
    repo, base, red1, red2 = corrected_unit(tmp_path, git_environ)
    record(repo, base=red1)
    blocked, allowed, human = split_allowed(ctx_of(repo, base, red2), [IDS[0], "tests.test_widget::test_other"])
    assert allowed == [f"{IDS[0]} (changed in place, a person's answer allowed it, Q-002)"]
    assert blocked == ["tests.test_widget::test_other"] and human == []


def test_without_the_record_the_later_red_is_a_blocker(tmp_path, git_environ):  # SCN-VER-433
    repo, base, red1, red2 = corrected_unit(tmp_path, git_environ)
    [finding] = check_tests(ctx_of(repo, base, red2)).findings
    assert finding.title == "a red step changed a test that an earlier step wrote"
    for name in ("test_a1", "test_a2", "test_a3"):
        assert f"tests/test_widget.py::{name}" in finding.detail
    assert f"task 1.1, red commit {red2[:10]}" in finding.detail


def test_the_record_exempts_only_the_commit_whose_first_parent_is_its_base(tmp_path, git_environ):  # SCN-VER-434
    repo, base, red1, red2 = corrected_unit(tmp_path, git_environ)
    record(repo, base=red1)
    repo.write({"tests/test_widget.py": widget(7)})
    red3 = repo.commit("red 3", task="1.1", tdd="red")  # another attempt changes the tests again, no new answer
    repo.events.append(event("task.red_ok", 4, task="1.1", base=red2, tests=IDS))
    [finding] = check_tests(ctx_of(repo, base, red3)).findings
    assert finding.title == "a red step changed a test that an earlier step wrote"
    assert f"red commit {red3[:10]}" in finding.detail and f"red commit {red2[:10]}" not in finding.detail
    record(repo, base=red2, seq=5, question="Q-003")  # a new answer, its own record and base
    out = check_tests(ctx_of(repo, base, red3))
    assert out.findings == [] and "(Q-002)" in out.note and "(Q-003)" in out.note


def test_a_test_of_another_class_with_the_same_function_name_is_never_exempted(tmp_path, git_environ):  # SCN-VER-434
    base_text = "class TestB:\n    def test_foo(self):\n        assert 1\n"
    repo, base = new_repo(tmp_path, git_environ, {"tests/test_widget.py": base_text})

    def own(v: int) -> str:
        return base_text + f"\n\nclass TestA:\n    def test_foo(self):\n        assert {v} == 0\n"

    repo.write({"tests/test_widget.py": own(8)})
    red1 = repo.commit("red 1", task="1.1", tdd="red")
    repo.write({"tests/test_widget.py": own(9).replace("assert 1\n", "assert 2\n", 1)})  # TestB.test_foo too
    red2 = repo.commit("red 2", task="1.1", tdd="red")
    repo.events.append(event("task.red_ok", 1, task="1.1", base=red1, tests=["tests.test_widget.TestA::test_foo"]))
    record(repo, base=red1, tests=["tests.test_widget.TestA::test_foo"])
    findings = check_tests(ctx_of(repo, base, red2)).findings
    details = "\n".join(f.detail for f in findings)
    assert "TestB.test_foo" in details and "TestA.test_foo" not in details  # the base test is the blocker alone
    assert [f.title for f in findings] == ["a pre-existing test was changed"]


# ---- a `removed` record exempts only the test it names, by its qualified name (review decision 3) ----

CLASSES = (
    "class TestA:\n    def test_foo(self):\n        assert {a}\n\n\n"
    "class TestB:\n    def test_foo(self):\n        assert {b}\n"
)


def removed(repo, test_id: str, seq: int = 9) -> None:
    repo.events.append(event("tests.superseded", seq, task="1.1", tests=[test_id], criteria=[], reason="removed"))


def test_a_removed_record_does_not_exempt_a_changed_base_test_of_another_class(tmp_path, git_environ):
    repo, base = new_repo(tmp_path, git_environ, {"tests/test_m.py": CLASSES.format(a=1, b=1)})
    repo.write({"tests/test_m.py": CLASSES.format(a=1, b=2)})  # TestB.test_foo, a test of the base, is changed
    head = repo.commit("red", task="1.1", tdd="red")
    removed(repo, "tests.test_m.TestA::test_foo")
    [finding] = check_tests(ctx_of(repo, base, head)).findings
    assert finding.title == "a pre-existing test was changed" and "TestB.test_foo" in finding.detail


def test_a_removed_record_exempts_the_test_it_names(tmp_path, git_environ):
    repo, base = new_repo(tmp_path, git_environ, {"tests/test_m.py": CLASSES.format(a=1, b=1)})
    repo.write({"tests/test_m.py": CLASSES.format(a=1, b=2)})
    head = repo.commit("red", task="1.1", tdd="red")
    removed(repo, "tests.test_m.TestB::test_foo")
    out = check_tests(ctx_of(repo, base, head))
    assert out.findings == [] and "tests/test_m.py::TestB.test_foo" in out.note


def test_a_removed_record_does_not_exempt_a_later_red_change_of_another_class(tmp_path, git_environ):
    repo, base = new_repo(tmp_path, git_environ)
    repo.write({"tests/test_m.py": CLASSES.format(a=1, b=1)})
    repo.commit("red 1", task="1.1", tdd="red")
    repo.write({"tests/test_m.py": CLASSES.format(a=1, b=2)})  # red 1's own TestB.test_foo, changed by red 2
    head = repo.commit("red 2", task="1.1", tdd="red")
    removed(repo, "tests.test_m.TestA::test_foo")
    [finding] = check_tests(ctx_of(repo, base, head)).findings
    assert finding.title == "a red step changed a test that an earlier step wrote"
    assert "TestB.test_foo" in finding.detail and "TestA.test_foo" not in finding.detail
    removed(repo, "tests.test_m.TestB::test_foo", seq=10)
    assert check_tests(ctx_of(repo, base, head)).findings == []
