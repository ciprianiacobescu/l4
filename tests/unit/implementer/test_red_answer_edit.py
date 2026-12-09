"""A person's answer lets red correct its own task's tests in place (L4-IMP-123, answer-red-edit 2.5).

The bench of `test_red_preexisting_tests.py`: the py_tdd unit, a fake agent, the real gate. A first red step writes the
task's own tests; a person's answer (a questions file and its `question.answered` record) names their file; a second red
step of the same task corrects them. A step that is to be refused for the tests it changes also adds a new test (or
corrects a granted one): `classify_red` judges a step with no new test before the guard that lists what it changed."""

import json

import pytest

from l4.agents.fake import Step
from l4.implementer.own_red import red_ids
from l4.implementer.tdd import run_green, run_red
from l4.redact import Redactor
from l4.specs.base import Task
from l4.specs.questions import (
    NewQuestion,
    QuestionKind,
    QuestionsFile,
    QuestionStatus,
    answer_sha256,
    raise_questions,
)
from l4.state.ledger import read_ledger
from l4.vcs.git import Git

from .conftest import HEADER, IMPL, KNOWN, STUB, UNKNOWN, green_step, result

TASK = Task("1.1", "1.1", "1.1 Add `apply_discount`", False, " ", 0, 3, 3)
WIDGET = "tests/test_widget.py"
BASE_TEST = "tests/test_pricing.py"
IDS = [f"tests.test_widget::test_a{i}" for i in range(1, 10)]
FIX = "add-discount-codes-fix-1"
NEW_TEST = f'\n\n@pytest.mark.l4("{KNOWN}")\ndef test_new():\n    assert apply_discount(5.0, "SAVE10") == 4.5\n'


def widget(
    right: tuple[int, ...] = (), *, count: int = 9, header: str = HEADER, extra: str = "", prefix: str = "a",
    skip: tuple[int, ...] = (), rename: dict[int, str] | None = None,
) -> str:  # fmt: skip
    """`count` own tests: `test_<prefix><i>` asserts the discount of `10 * i` at 0.8 (wrong) or, for `i` in `right`, at
    0.9. Test 3 traces UNKNOWN, the others KNOWN."""
    blocks = []
    for i in range(1, count + 1):
        if i in skip:
            continue
        value = round(10.0 * i * (0.9 if i in right else 0.8), 2)
        marker = UNKNOWN if i == 3 and prefix == "a" else KNOWN
        name = (rename or {}).get(i, f"test_{prefix}{i}")
        blocks.append(
            f'@pytest.mark.l4("{marker}")\ndef {name}():\n    assert apply_discount({10.0 * i}, "SAVE10") == {value}\n'
        )
    return header + extra + "\n\n".join(blocks)


def step(text: str, *, path: str = WIDGET, criteria=(KNOWN,), stub: bool = False, **more: str) -> Step:
    writes = {path: text, **more}
    if stub:
        writes["src/pytdd/pricing.py"] = STUB
    return Step(writes=writes, structured=result("red", criteria_ids=list(criteria)))


def first(text: str | None = None, **kw) -> Step:
    return step(widget() if text is None else text, stub=True, criteria=(KNOWN, UNKNOWN), **kw)


def person_commit(bench, message: str) -> str:
    bench.wb.git.run("add", "-A")
    bench.wb.git.run("-c", "user.name=t", "-c", "user.email=t@x.invalid", "commit", "-q", "-m", message)
    return bench.wb.head()


def answer(
    bench, *, names: tuple[str, ...] = (WIDGET,), status=QuestionStatus.ANSWERED, by: str | None = "human",
    fix_unit: str | None = None, edit_after: bool = False, files: dict[str, str] | None = None,
) -> str:  # fmt: skip
    """Q-001 of the unit answered by a person and committed, its record in the ledger; returns the commit. `by` None:
    no record. `edit_after`: the record is of the text before an edit. `files`: more files of the same commit."""
    unit = bench.wb.ref.path
    asked = NewQuestion(
        "A red test asserts a wrong value",
        QuestionKind.TECHNICAL,
        ("1.1",),
        f"`{WIDGET}` asserts 0.8",
        "now",
        ("a", "b"),
    )
    raise_questions(unit, "add-discount-codes", [asked], redactor=Redactor({}))
    file = QuestionsFile.load(unit / "questions.md").set_status("Q-001", status)
    if status is QuestionStatus.ANSWERED:
        text = "Yes: correct " + ", ".join(f"`{n}`" for n in names) + ", the rate is 0.9."
        body = file.get("Q-001").answer.body
        file = QuestionsFile.parse(file.data[: body.end] + text.encode() + b"\n" + file.data[body.end :])
    digest = answer_sha256(file.get("Q-001"))
    if edit_after:
        file = QuestionsFile.parse(file.data.replace(b"the rate is 0.9", b"the rate is 0.95"))
    file.save(unit / "questions.md")
    for path, content in (files or {}).items():
        (bench.wb.worktree / path).write_text(content)
    sha = person_commit(bench, "a person answers")
    if by is not None:
        extra = {"fix_unit": fix_unit} if fix_unit else {}
        bench.writer.append("question.answered", id="Q-001", by=by, answer_sha256=digest, **extra)
    return sha


def lines(bench) -> list[str]:
    folder = bench.wb.ref.path / ".l4" / "ledger"
    return [line for f in sorted(folder.glob("*.jsonl")) for line in f.read_text().splitlines()]


def kinds(bench) -> list[str]:
    return [json.loads(line)["type"] for line in lines(bench)]


def after(bench, mark: int, kind: str) -> list[dict]:
    """The events of `kind` written after the first `mark` events."""
    return [e for e in map(json.loads, lines(bench)[mark:]) if e["type"] == kind]


def prompt_of(bench, stem: str) -> str:
    """The red prompt of the step `stem` (`<task>-red-<attempt>`) as the agent was sent it."""
    return bench.wb.agent_log_paths(stem)[1].with_suffix(".prompt.md").read_text()


HEADING = "# Existing tests this answer lets you correct"


def tamper(bench) -> list[dict]:
    return [e for e in bench.events("guard.test_tamper") if e.get("rule") == "pre-existing test"]


def superseded(bench, reason: str = "answer") -> list[dict]:
    return [e for e in bench.events("tests.superseded") if e.get("reason") == reason]


def started(make_bench, steps: list[Step]):
    """The bench of the script `steps`, whose first step has run: task 1.1's first red step, accepted."""
    bench = make_bench(steps)
    out = run_red(bench.wb, TASK, attempt=1)
    assert out.status == "ok", out.reason
    return bench


def bench_of(make_bench, steps_of):
    """A bench whose script `steps_of(<text of the base test file>)` is built from the unit's base."""
    bench = make_bench([])
    bench.adapter._script += steps_of((bench.wb.worktree / BASE_TEST).read_text())
    return bench


# ---- SCN-IMP-653, 654: corrected in place ----


def test_three_own_tests_are_corrected_in_place_and_green_passes(make_bench):  # SCN-IMP-653
    bench = started(
        make_bench, [first(widget(count=3)), step(widget((1, 2, 3), count=3), criteria=(KNOWN, UNKNOWN)), green_step()]
    )
    base = answer(bench)
    mark = len(kinds(bench))
    out = run_red(bench.wb, TASK, attempt=2)
    assert out.status == "ok", out.reason
    three = IDS[:3]
    assert out.new_ids == frozenset(three)  # a step that only corrects granted tests is not a `no new test` step
    [granted] = after(bench, mark, "task.red_unfrozen")
    assert granted["task"] == "1.1" and granted["question"] == "Q-001" and granted["by"] == "human"
    assert granted["paths"] == [WIDGET] and granted["kept"] == [] and sorted(granted["tests"]) == three
    assert len(granted["answer_sha256"]) == 64
    order = kinds(bench)[mark:]
    assert order.index("task.red_unfrozen") < order.index("prompt.rendered")  # before the agent runs
    prompt = prompt_of(bench, "1.1-red-2")  # SCN-IMP-663: the three tests and the question, no copy
    assert HEADING in prompt and "Q-001" in prompt and "- tests/test_widget.py::test_a1 (Q-001)" in prompt
    assert HEADING not in prompt_of(bench, "1.1-red-1")
    assert tamper(bench) == []
    [record] = superseded(bench)
    assert record["tests"] == three and record["vanished"] == [] and record["base"] == base
    assert record["question"] == "Q-001" and record["language"] == "python" and record["criteria"] == []
    assert after(bench, mark, "task.red_ok")[-1]["tests"] == three
    assert order.index("tests.superseded") < order.index("task.red_ok")
    done = run_green(bench.wb, TASK, out, attempt=1)  # the next green reads the same answer (L4-IMP-015)
    assert done.status == "ok", done.reason
    [unfrozen] = [e for e in bench.events("task.unfrozen") if e["reason"] == "human_answer"]
    assert unfrozen["paths"] == [WIDGET] and unfrozen["by"] == "human"
    assert [e for e in bench.events("guard.test_tamper") if e.get("phase") == "green"] == []
    assert len(bench.events("task.done")) == 1


def test_a_helper_that_only_the_own_tests_read_is_corrected_in_place(make_bench):  # SCN-IMP-654
    helped = widget(extra="RATE = 0.8\n\n\n", count=3)
    for amount, value in (("10.0", "8.0"), ("20.0", "16.0"), ("30.0", "24.0")):
        helped = helped.replace(f"== {value}", f"== round({amount} * RATE, 2)")
    corrected = helped.replace("RATE = 0.8", "RATE = 0.9")
    bench = started(make_bench, [first(helped), step(corrected, criteria=(KNOWN, UNKNOWN))])
    answer(bench)
    out = run_red(bench.wb, TASK, attempt=2)
    assert out.status == "ok", out.reason
    assert tamper(bench) == []
    assert superseded(bench)[0]["tests"] == IDS[:3]
    assert bench.events("task.red_ok")[-1]["tests"] == IDS[:3]


# ---- SCN-IMP-655, 656, 657, 671: what stays protected ----


def test_a_test_of_the_unit_base_stays_protected_beside_the_grant(make_bench):  # SCN-IMP-655
    bench = bench_of(
        make_bench,
        lambda original: [first(), step(widget((1,)), **{BASE_TEST: original.replace("== 3.75", "== 3.75 or True")})],
    )
    assert run_red(bench.wb, TASK, attempt=1).status == "ok"
    head = answer(bench, names=(WIDGET, BASE_TEST))
    mark = len(kinds(bench))
    out = run_red(bench.wb, TASK, attempt=2)
    assert out.status == "failed"
    assert out.reason.startswith(
        "red changed tests that existed before this step: tests/test_pricing.py::test_total_adds_prices ("
    )
    assert "test_a1" not in out.reason  # the granted test is not named
    assert HEADING.removeprefix("# ") in out.excerpt  # the advice of the rejection names the exception (SCN-IMP-663)
    [event] = [e for e in after(bench, mark, "guard.test_tamper") if e["rule"] == "pre-existing test"]
    assert event["phase"] == "red" and event["action"] == "rejected" and event["path"] == BASE_TEST
    assert after(bench, mark, "tests.superseded") == [] and bench.wb.head() == head  # nothing committed


def in_the_base_file(original: str) -> str:
    """The base test file with task 1.1's own tests a1..a3 appended to it."""
    return original + "\n\nimport pytest\nfrom pytdd.pricing import apply_discount\n\n\n" + widget(count=3, header="")


def test_a_base_test_of_a_shared_file_is_named_alone(make_bench):  # SCN-IMP-655
    bench = bench_of(
        make_bench,
        lambda original: [
            first(in_the_base_file(original), path=BASE_TEST),
            step(
                in_the_base_file(original).replace("== 8.0", "== 9.0").replace("== 3.75", "== 3.75 or True"),
                path=BASE_TEST,
            ),
            step(in_the_base_file(original).replace("== 8.0", "== 9.0"), path=BASE_TEST, criteria=(KNOWN,)),
        ],
    )
    assert run_red(bench.wb, TASK, attempt=1).status == "ok"
    answer(bench, names=(BASE_TEST,))
    refused = run_red(bench.wb, TASK, attempt=2)
    assert refused.status == "failed" and "tests/test_pricing.py::test_total_adds_prices" in refused.reason
    assert "test_a1" not in refused.reason and superseded(bench) == []
    accepted = run_red(bench.wb, TASK, attempt=3)
    assert accepted.status == "ok", accepted.reason
    assert superseded(bench)[0]["tests"] == ["tests.test_pricing::test_a1"]


def test_another_tasks_test_in_the_file_stays_protected(make_bench):  # SCN-IMP-656, SCN-IMP-671
    other = widget(count=2, header="", prefix="c")
    bench = make_bench([first(), step(widget((1,)) + "\n\n" + other.replace("== 8.0", "== 9.0"))])
    assert run_red(bench.wb, TASK, attempt=1).status == "ok"
    (bench.wb.worktree / WIDGET).write_text(widget() + "\n\n" + other)  # task C's red step wrote test_c1, test_c2
    base = bench.wb.head()
    sha = person_commit(bench, "red of task C")
    c1 = "tests.test_widget::test_c1"
    bench.writer.append("task.red_ok", task="C", base=base, tests=[c1, "tests.test_widget::test_c2"])
    bench.writer.append("task.red_committed", task="C", base=base, sha=sha)
    bench.writer.append("task.done", task="C", base=sha)
    answer(bench)
    out = run_red(bench.wb, TASK, attempt=2)
    assert out.status == "failed" and "tests/test_widget.py::test_c1" in out.reason
    assert "test_a1" not in out.reason and superseded(bench) == []


def test_a_statement_that_every_test_reaches_keeps_the_attempt_rejected(make_bench):  # SCN-IMP-657
    bench = bench_of(
        make_bench,
        lambda original: [
            first(in_the_base_file(original), path=BASE_TEST),
            step(in_the_base_file(original).replace("== 8.0", "== 9.0") + "\nprint('setup')\n", path=BASE_TEST),
        ],
    )
    assert run_red(bench.wb, TASK, attempt=1).status == "ok"
    answer(bench, names=(BASE_TEST,))
    out = run_red(bench.wb, TASK, attempt=2)
    assert out.status == "failed" and out.reason.startswith("red changed tests that existed before this step: ")
    assert "test_total_adds_prices" in out.reason and "test_a1" not in out.reason
    assert superseded(bench) == []


# ---- SCN-IMP-658: a corrected test is judged like a new one ----


def test_a_corrected_test_that_passes_fails_the_attempt(make_bench):  # SCN-IMP-658
    passing = widget((2,)).replace('apply_discount(10.0, "SAVE10") == 8.0', "True")  # a2 fails: no pre-satisfied run
    bench = started(make_bench, [first(), step(passing)])
    head = answer(bench)
    out = run_red(bench.wb, TASK, attempt=2)
    assert out.status == "failed" and out.reason.startswith("new tests passed before implementation: ")
    assert "tests.test_widget::test_a1" in out.reason
    assert superseded(bench) == [] and bench.wb.head() == head


def test_a_corrected_test_that_raises_a_type_error_fails_as_a_new_test_does(make_bench):  # SCN-IMP-658
    crashing = widget().replace('apply_discount(10.0, "SAVE10") == 8.0', 'apply_discount(10.0, "SAVE10", 1) == 8.0')
    bench = started(make_bench, [first(), step(crashing)])
    answer(bench)
    out = run_red(bench.wb, TASK, attempt=2)
    assert out.status == "failed" and out.reason.startswith("new tests fail with an error that is neither")
    assert "tests.test_widget::test_a1" in out.reason and superseded(bench) == []


# ---- SCN-IMP-659: an answer that does not grant ----


@pytest.mark.parametrize("case", ["no record", "edited text", "answered by the clarifier"])
def test_an_answer_that_does_not_grant_changes_nothing(make_bench, case):  # SCN-IMP-659
    bench = started(make_bench, [first(), step(widget((1,)) + NEW_TEST)])
    if case == "no record":
        head = answer(bench, by=None)
    elif case == "edited text":
        head = answer(bench, edit_after=True)
    else:
        head = answer(bench, status=QuestionStatus.ANSWERED_BY_CLARIFIER, by="clarifier")
    mark = len(kinds(bench))
    out = run_red(bench.wb, TASK, attempt=2)
    assert out.status == "failed" and out.reason.startswith(
        "red changed tests that existed before this step: tests/test_widget.py::test_a1 ("
    )
    assert after(bench, mark, "task.red_unfrozen") == [] and superseded(bench) == [] and bench.wb.head() == head


# ---- SCN-IMP-661: a deletion and a changed rename stay refused; nine tests with one answer ----


def test_a_deletion_and_a_changed_rename_stay_refused_nine_tests_are_corrected(make_bench):  # SCN-IMP-661
    deleted = widget((1,), skip=(2,))
    renamed = widget((3,), rename={3: "test_a3_new"})
    bench = started(
        make_bench,
        [
            first(),
            step(deleted),
            step(renamed, criteria=(UNKNOWN,)),
            step(widget(tuple(range(1, 10))), criteria=(KNOWN, UNKNOWN)),
        ],
    )
    answer(bench)
    gone = run_red(bench.wb, TASK, attempt=2)
    assert gone.status == "failed" and "tests/test_widget.py::test_a2 (it was deleted)" in gone.reason
    moved = run_red(bench.wb, TASK, attempt=3)
    assert moved.status == "failed" and "tests/test_widget.py::test_a3 (it was deleted)" in moved.reason
    assert superseded(bench) == []
    mark = len(kinds(bench))
    done = run_red(bench.wb, TASK, attempt=4)
    assert done.status == "ok", done.reason
    assert superseded(bench)[0]["tests"] == IDS and bench.events("task.red_ok")[-1]["tests"] == IDS
    [granted] = after(bench, mark, "task.red_unfrozen")
    assert len(granted["tests"]) == 9 and granted["kept"] == []


# ---- SCN-IMP-662, 656, 677: a fix unit's context ----


def fixes(right: tuple[int, ...] = ()) -> str:
    """The parent's tests a1..a3 and the fix unit's own `test_f1` and `test_f2`, in one file."""
    return widget(count=3) + "\n\n" + widget(right, count=2, header="", prefix="f")


def fix_bench(make_bench, steps: list[Step]):
    bench = started(make_bench, [first(widget(count=3)), *steps])  # the parent's own test_a1..a3
    bench.wb.event_context = {"fix_unit": FIX}
    out = run_red(bench.wb, TASK, attempt=1)  # the fix unit's first red step: test_f1 and test_f2
    assert out.status == "ok", out.reason
    return bench


def test_a_fix_units_red_corrects_its_own_earlier_tests(make_bench):  # SCN-IMP-662
    bench = fix_bench(make_bench, [step(fixes(), criteria=(KNOWN,)), step(fixes((1,)), criteria=(KNOWN,))])
    answer(bench, fix_unit=FIX)
    out = run_red(bench.wb, TASK, attempt=2)
    assert out.status == "ok", out.reason
    [record] = superseded(bench)
    assert record["tests"] == ["tests.test_widget::test_f1"] and record["fix_unit"] == FIX
    [granted] = bench.events("task.red_unfrozen")
    assert granted["fix_unit"] == FIX
    assert sorted(granted["tests"]) == ["tests.test_widget::test_f1", "tests.test_widget::test_f2"]


def test_a_fix_units_red_may_not_change_the_parents_test(make_bench):  # SCN-IMP-656
    changed = widget((1,), count=3) + "\n\n" + widget(count=2, header="", prefix="f") + NEW_TEST
    bench = fix_bench(make_bench, [step(fixes(), criteria=(KNOWN,)), step(changed, criteria=(KNOWN,))])
    answer(bench, fix_unit=FIX)
    out = run_red(bench.wb, TASK, attempt=2)
    assert out.status == "failed" and "tests/test_widget.py::test_a1 (" in out.reason
    assert superseded(bench) == []


def test_the_parents_record_grants_a_fix_unit_nothing(make_bench):  # SCN-IMP-677
    bench = fix_bench(make_bench, [step(fixes(), criteria=(KNOWN,)), step(fixes((1,)) + NEW_TEST, criteria=(KNOWN,))])
    answer(bench)  # recorded without `fix_unit`: the unit's own Q-001, not the fix unit's
    out = run_red(bench.wb, TASK, attempt=2)
    assert out.status == "failed" and "tests/test_widget.py::test_f1 (" in out.reason
    assert bench.events("task.red_unfrozen") == [] and superseded(bench) == []


# ---- SCN-IMP-664: another language ----


def test_a_typescript_test_file_gets_no_grant(make_bench):  # SCN-IMP-664
    bench = make_bench([step("it('right', () => expect(1).toBe(1))\n", path="tests/widget.test.ts", criteria=())])
    base = bench.wb.head()
    (bench.wb.worktree / "tests").mkdir(exist_ok=True)
    (bench.wb.worktree / "tests" / "widget.test.ts").write_text("it('wrong', () => expect(1).toBe(2))\n")
    sha = person_commit(bench, "the earlier red step's test")
    bench.writer.append("task.red_ok", task="1.1", base=base, tests=["tests/widget.test.ts::wrong"])
    bench.writer.append("task.red_committed", task="1.1", base=base, sha=sha)
    answer(bench, names=("tests/widget.test.ts",))
    out = run_red(bench.wb, TASK, attempt=2)
    assert out.status == "failed" and not out.reason.startswith("red changed tests that existed")
    assert bench.events("task.red_unfrozen") == [] and superseded(bench) == []
    assert HEADING not in prompt_of(bench, "1.1-red-2")


# ---- SCN-IMP-673: a changed parametrisation ----

PARAM = (
    HEADER + '@pytest.mark.parametrize("rate", [{rate}])\n@pytest.mark.l4("{known}")\n'
    'def test_a1(rate):\n    assert apply_discount(10.0, "SAVE10") == rate\n\n\n'
    '@pytest.mark.l4("{unknown}")\ndef test_a2():\n    assert apply_discount(20.0, "SAVE10") == 18.0\n'
)


def test_a_changed_parametrisation_vanishes_the_old_ids(make_bench):  # SCN-IMP-673
    wrong = PARAM.format(rate=8.0, known=KNOWN, unknown=UNKNOWN)
    right = PARAM.format(rate=9.0, known=KNOWN, unknown=UNKNOWN)
    bench = started(make_bench, [first(wrong), step(right, criteria=(KNOWN,))])
    answer(bench)
    out = run_red(bench.wb, TASK, attempt=2)
    assert out.status == "ok", out.reason
    [record] = superseded(bench)
    assert record["vanished"] == ["tests.test_widget::test_a1[8.0]"]
    assert record["tests"] == ["tests.test_widget::test_a1[9.0]"]
    assert bench.events("task.red_ok")[-1]["tests"] == ["tests.test_widget::test_a1[9.0]"]
    folded = red_ids(read_ledger(bench.wb.ref.path).events)
    assert "tests.test_widget::test_a1[9.0]" in folded and "tests.test_widget::test_a1[8.0]" not in folded


# ---- SCN-IMP-674: the class chain is part of a test's name ----

BASE_B = "import pytest\n\n\nclass TestB:\n    def test_foo(self):\n        assert 1\n"
CLASS_A = (
    "\n\nfrom pytdd.pricing import apply_discount\n\n\n"
    'class TestA:\n    @pytest.mark.l4("{known}")\n    def test_foo(self):\n'
    '        assert apply_discount(10.0, "SAVE10") == {rate}\n\n    @pytest.mark.l4("{unknown}")\n'
    '    def test_bar(self):\n        assert apply_discount(20.0, "SAVE10") == 18.0\n'
)


def test_a_test_of_another_class_with_the_same_function_name_is_a_base_test(tdd_repo, make_bench):  # SCN-IMP-674
    git = Git(tdd_repo.repo, environ=tdd_repo.environ)
    (tdd_repo.repo / WIDGET).write_text(BASE_B)
    git.run("add", "-A")
    git.run("-c", "user.name=t", "-c", "user.email=t@x.invalid", "commit", "-q", "-m", "a base test of TestB")
    git.push("origin", ["main"])
    wrong = BASE_B + CLASS_A.format(known=KNOWN, unknown=UNKNOWN, rate=8.0)
    right = BASE_B + CLASS_A.format(known=KNOWN, unknown=UNKNOWN, rate=9.0)
    bench = started(
        make_bench,
        [first(wrong), step(right.replace("assert 1", "assert 2"), criteria=(KNOWN,)), step(right, criteria=(KNOWN,))],
    )
    answer(bench)
    refused = run_red(bench.wb, TASK, attempt=2)
    assert refused.status == "failed" and "tests/test_widget.py::TestB.test_foo" in refused.reason
    assert "TestA.test_foo" not in refused.reason and superseded(bench) == []
    accepted = run_red(bench.wb, TASK, attempt=3)
    assert accepted.status == "ok", accepted.reason
    [record] = superseded(bench)
    assert record["tests"] == ["tests.test_widget.TestA::test_foo"]


# ---- SCN-IMP-675: a corrected test that passed at the step's base is no regression ----


def test_a_corrected_test_that_passed_at_the_base_is_no_regression(make_bench):  # SCN-IMP-675
    right = widget((3,), count=3)  # test_a3 asserts the right 0.9 and passes once the code exists
    bench = started(make_bench, [first(right), step(right.replace("== 27.0", "== 26.0"), criteria=(UNKNOWN,))])
    answer(bench, files={"src/pytdd/pricing.py": IMPL})  # another task's code makes test_a3 pass
    out = run_red(bench.wb, TASK, attempt=2)
    assert out.status == "ok", out.reason
    assert "tests.test_widget::test_a3" in out.new_ids
    assert superseded(bench)[0]["tests"] == ["tests.test_widget::test_a3"]


# ---- SCN-IMP-677 at green: a fix unit's task reads its own record only ----


def green_correcting() -> Step:
    return Step(writes={WIDGET: widget((1, 2, 3), count=3), "src/pytdd/pricing.py": IMPL}, structured=result("green"))


def fix_unit_green(make_bench, *, record_of: str | None):
    """A fix unit's task: red wrote three wrong tests, a person answered Q-001 naming their file, and green corrects
    them. `record_of`: the `fix_unit` of the ledger record (None: the parent unit's own record)."""
    bench = make_bench([first(widget(count=3)), green_correcting()])
    bench.wb.event_context = {"fix_unit": FIX}
    red = run_red(bench.wb, TASK, attempt=1)
    assert red.status == "ok", red.reason
    answer(bench, fix_unit=record_of)
    return bench, run_green(bench.wb, TASK, red, attempt=1)


def test_the_parents_record_does_not_unfreeze_a_fix_units_green(make_bench):  # SCN-IMP-677
    bench, green = fix_unit_green(make_bench, record_of=None)
    assert green.status == "failed" and bench.events("task.unfrozen") == []
    assert (bench.wb.worktree / WIDGET).read_text() == widget(count=3)  # the frozen test was put back


def test_a_fix_units_own_record_unfreezes_its_green(make_bench):  # SCN-IMP-677
    bench, green = fix_unit_green(make_bench, record_of=FIX)
    assert green.status == "ok", green.reason
    [unfrozen] = bench.events("task.unfrozen")
    assert unfrozen["paths"] == [WIDGET] and unfrozen["reason"] == "human_answer" and unfrozen["fix_unit"] == FIX
