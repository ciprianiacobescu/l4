"""A person's answer lets red correct the task's own earlier tests: the grant (L4-IMP-123, answer-red-edit 2.3).

`eligible_answers` is the part of `unfrozen()` that green and red share; `answer_edit.red_grant` is red's grant: the own
tests (`own_red.own_tests`) of the files that an eligible answer names. Both run over a ledger, a questions file and a
git repository, without the bench."""

from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from l4.gates.junit import TestCase, TestReport
from l4.implementer.answer_edit import red_grant
from l4.implementer.guards import FreezeManifest, FrozenFile
from l4.implementer.named_tests import MAX_NAMED_TESTS
from l4.implementer.unfreeze import MAX_PATHS_PER_QUESTION, eligible_answers, unfrozen
from l4.redact import Redactor
from l4.specs.base import Task
from l4.specs.questions import (
    NewQuestion,
    QuestionKind,
    QuestionsFile,
    QuestionStatus,
    answer_sha256,
    answered_by,
    raise_questions,
)
from l4.state.ledger import LedgerEvent

from ..verifier._integrity_helpers import new_repo
from ._own_red_helpers import OWN, ev, own_repo, workbench_of

WIDGET = "tests/test_widget.py"
OWN_TESTS = (
    (WIDGET, "TestA.test_bar"),
    (WIDGET, "TestA.test_foo"),
    (WIDGET, "test_own"),
    (WIDGET, "test_param"),
)
SUGGESTION = f"Change `{WIDGET}`: the wrong value is 3, not 4."
CONTEXT = f"`{WIDGET}` asserts the wrong value."
TASK = SimpleNamespace(key="A")
SCOPE = frozenset({"A"})
BASE_REPORT = TestReport(
    {
        i: TestCase(i, "failed")  # type: ignore[arg-type]
        for i in (
            "tests.test_widget.TestA::test_foo",
            "tests.test_widget.TestA::test_bar",
            "tests.test_widget::test_own",
            "tests.test_widget::test_param[1]",
            "tests.test_widget::test_param[2]",
            "tests.test_widget.TestB::test_foo",
            "tests.test_widget::test_base",
        )
    }
)


def sub(tmp_path, name: str):
    folder = tmp_path / name
    folder.mkdir()
    return folder


def sub_dir(tmp_path, name: str):
    folder = tmp_path / name
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def ask(folder, *, kind=QuestionKind.TECHNICAL, tasks=("A",), title="The test asserts a wrong value", context=CONTEXT):
    raise_questions(
        folder, "add-x", [NewQuestion(title, kind, tasks, context, "now", ("a", "b"))], redactor=Redactor({})
    )
    return QuestionsFile.load(folder / "questions.md")


def with_status(file, status: QuestionStatus, *, suggestion: str = SUGGESTION, answer: str | None = None):
    if suggestion:
        file = file.set_suggestion("Q-001", suggestion, redactor=Redactor({}))
    file = file.set_status("Q-001", status)
    if answer is not None:
        body = file.get("Q-001").answer.body
        file = QuestionsFile.parse(file.data[: body.end] + answer.encode() + b"\n" + file.data[body.end :])
    return file


def put(folder, file):
    """Write `file` to the questions file of `folder`: red reads the file the unit holds."""
    (folder / "questions.md").write_bytes(file.data)
    return file


def answered(folder, *, answer: str = f"Yes: correct `{WIDGET}`, the value is 3.", **ask_over):
    """The question Q-001 of `folder`, Status `answered` with `answer`."""
    return put(folder, with_status(ask(folder, **ask_over), QuestionStatus.ANSWERED, suggestion="", answer=answer))


def record(file, *, by: str | None = None, digest: str | None = None, fix_unit: str | None = None, seq: int = 50):
    question = file.get("Q-001")
    data = {"id": "Q-001", "by": by or answered_by(question), "answer_sha256": digest or answer_sha256(question)}
    if by == "delegate":
        data.update(profile="delegate-opus", model="claude-opus-5-5")
    if fix_unit:
        data["fix_unit"] = fix_unit
    return LedgerEvent(
        datetime(2026, 11, 29, tzinfo=UTC), "r-20261129T0000Z-aaaa", "openspec:x", seq, "question.answered", data
    )


def grant_wb(repo, events, folder, *, fix_unit: str | None = None, key: str = "A"):
    wb = workbench_of(repo, events, fix_unit=fix_unit)
    wb.ref = SimpleNamespace(path=folder)
    wb.provider = SimpleNamespace(tasks=lambda ref: [Task(key, key, f"{key} work", False, " ", 0, 3, 3)])
    return wb


def grant_of(tmp_path, git_environ, folder, *records, own_text: str = OWN, fix_unit: str | None = None):
    repo, events = own_repo(sub_dir(tmp_path, "repo"), git_environ, own_text, fix_unit=fix_unit)
    wb = grant_wb(repo, events, folder, fix_unit=fix_unit)
    return red_grant(wb, TASK, BASE_REPORT, events=[*events, *records])


# ---- eligible_answers and unfrozen() give the grants they gave before ----

MANIFEST = FreezeManifest("r" * 40, {WIDGET: FrozenFile("a" * 64, "test")}, ())
ROWS = {
    "answered by a person": (QuestionStatus.ANSWERED, "human", QuestionKind.TECHNICAL, ("A",), True),
    "answered, recorded for an agent": (QuestionStatus.ANSWERED, "agent", QuestionKind.TECHNICAL, ("A",), True),
    "accepted by a person": (QuestionStatus.ACCEPTED, "human", QuestionKind.TECHNICAL, ("A",), True),
    "answered by the clarifier": (
        QuestionStatus.ANSWERED_BY_CLARIFIER,
        "clarifier",
        QuestionKind.TECHNICAL,
        ("A",),
        False,
    ),
    "still open": (QuestionStatus.OPEN, "human", QuestionKind.TECHNICAL, ("A",), False),
    "a verdict question": (QuestionStatus.ANSWERED, "human", QuestionKind.VERDICT, ("A",), False),
    "a harness question": (QuestionStatus.ANSWERED, "human", QuestionKind.HARNESS, ("A",), False),
    "another task's question": (QuestionStatus.ANSWERED, "human", QuestionKind.TECHNICAL, ("B",), False),
}


@pytest.mark.parametrize("name", sorted(ROWS))
def test_eligible_answers_and_unfrozen_agree(tmp_path, name):
    status, by, kind, tasks, expected = ROWS[name]
    file = with_status(
        ask(tmp_path, kind=kind, tasks=tasks),
        status,
        answer=f"Edit {WIDGET}." if status is QuestionStatus.ANSWERED else None,
    )
    events = [record(file, by=by)]
    eligible = eligible_answers(file.questions, events, SCOPE)
    granted = unfrozen(file.questions, events, SCOPE, MANIFEST)
    assert bool(eligible) is expected
    assert [e.question.id for e in eligible] == [g.question for g in granted.grants]
    assert [e.by for e in eligible] == [g.by for g in granted.grants]
    for entry in eligible:
        assert entry.digest == answer_sha256(file.get("Q-001")) and entry.answer


def test_a_delegate_accept_is_eligible_only_with_the_switch(tmp_path):
    file = with_status(ask(tmp_path), QuestionStatus.ACCEPTED)
    events = [record(file, by="delegate")]
    assert eligible_answers(file.questions, events, SCOPE) == []
    [entry] = eligible_answers(file.questions, events, SCOPE, delegate_unfreeze=True)
    assert (entry.by, entry.profile, entry.model) == ("delegate", "delegate-opus", "claude-opus-5-5")
    [grant] = unfrozen(file.questions, events, SCOPE, MANIFEST, delegate_unfreeze=True).grants
    assert (grant.by, grant.reason, grant.profile) == ("delegate", "delegate_answer", "delegate-opus")


def test_an_edited_text_or_no_record_is_not_eligible(tmp_path):
    file = answered(tmp_path)
    assert eligible_answers(file.questions, [], SCOPE) == []
    assert eligible_answers(file.questions, [record(file, digest="0" * 64)], SCOPE) == []


def test_the_record_is_matched_by_the_fix_unit_when_one_is_given(tmp_path):  # SCN-IMP-677
    file = answered(tmp_path)
    parents = [record(file)]
    in_fix = [record(file, fix_unit="A-fix-1")]
    assert eligible_answers(file.questions, parents, SCOPE, fix_unit="A-fix-1") == []
    assert eligible_answers(file.questions, in_fix, SCOPE, fix_unit=None) == []
    assert len(eligible_answers(file.questions, in_fix, SCOPE, fix_unit="A-fix-1")) == 1
    assert len(eligible_answers(file.questions, parents, SCOPE, fix_unit=None)) == 1
    assert len(eligible_answers(file.questions, in_fix, SCOPE)) == 1  # no context given: any record, as before
    assert eligible_answers(file.questions, [record(file, fix_unit="A-fix-2")], SCOPE, fix_unit="A-fix-1") == []
    delegate = with_status(ask(sub(tmp_path, "d")), QuestionStatus.ACCEPTED)
    mine = [record(delegate, by="delegate")]
    assert eligible_answers(delegate.questions, mine, SCOPE, delegate_unfreeze=True, fix_unit="A-fix-1") == []
    other = [record(delegate, by="delegate", fix_unit="A-fix-1")]
    assert len(eligible_answers(delegate.questions, other, SCOPE, delegate_unfreeze=True, fix_unit="A-fix-1")) == 1


def test_unfrozen_reads_a_fix_units_own_record_only(tmp_path):  # SCN-IMP-677 for green
    file = answered(tmp_path)
    assert unfrozen(file.questions, [record(file)], SCOPE, MANIFEST, fix_unit="A-fix-1").paths == ()
    assert unfrozen(file.questions, [record(file, fix_unit="A-fix-1")], SCOPE, MANIFEST, fix_unit="A-fix-1").paths == (
        WIDGET,
    )
    assert unfrozen(file.questions, [record(file)], SCOPE, MANIFEST).paths == (WIDGET,)


# ---- red_grant ----


def test_a_recorded_answer_that_names_the_file_grants_its_own_tests(tmp_path, git_environ):  # SCN-IMP-653
    folder = sub(tmp_path, "q")
    file = answered(folder)
    got = grant_of(tmp_path, git_environ, folder, record(file))
    assert got.files == (WIDGET,) and got.tests == OWN_TESTS
    assert got.question == "Q-001" and got.digest == answer_sha256(file.get("Q-001")) and got.by == "human"
    assert got.kept == ()
    assert got.ids == (
        "tests.test_widget.TestA::test_bar",
        "tests.test_widget.TestA::test_foo",
        "tests.test_widget::test_own",
        "tests.test_widget::test_param[1]",
        "tests.test_widget::test_param[2]",
    )  # the ids of the base report that name a granted test; TestB.test_foo is a base test
    [one] = got.grants
    assert (one.question, one.by, one.paths, one.tests) == ("Q-001", "human", (WIDGET,), OWN_TESTS)
    assert one.ids == got.ids


def test_an_agent_s_answer_grants_as_an_agent(tmp_path, git_environ):
    folder = sub(tmp_path, "q")
    got = grant_of(tmp_path, git_environ, folder, record(answered(folder), by="agent"))
    assert got.tests == OWN_TESTS and got.by == "agent"


def test_an_accepted_suggestion_that_the_question_names_grants(tmp_path, git_environ):
    folder = sub(tmp_path, "q")
    file = put(folder, with_status(ask(folder), QuestionStatus.ACCEPTED))
    assert grant_of(tmp_path, git_environ, folder, record(file)).tests == OWN_TESTS


@pytest.mark.parametrize(
    "case",
    ["no record", "edited text", "clarifier", "delegate accept", "verdict", "harness", "other task", "unnamed file"],
)
def test_an_answer_that_does_not_grant_gives_red_nothing(tmp_path, git_environ, case):  # SCN-IMP-659
    folder = sub(tmp_path, "q")
    if case == "clarifier":
        file = put(folder, with_status(ask(folder), QuestionStatus.ANSWERED_BY_CLARIFIER))
    elif case == "delegate accept":
        file = put(folder, with_status(ask(folder), QuestionStatus.ACCEPTED))
    elif case == "verdict":
        file = answered(folder, kind=QuestionKind.VERDICT)
    elif case == "harness":
        file = answered(folder, kind=QuestionKind.HARNESS)
    elif case == "other task":
        file = answered(folder, tasks=("B",))
    elif case == "unnamed file":
        file = answered(folder, answer="Yes, correct the value.")
    else:
        file = answered(folder)
    records = {
        "no record": [],
        "edited text": [record(file, digest="0" * 64)],
        "clarifier": [record(file, by="clarifier")],
        "delegate accept": [record(file, by="delegate")],
    }.get(case, [record(file, by="human")])
    got = grant_of(tmp_path, git_environ, folder, *records)
    assert got.tests == () and got.files == () and got.grants == () and got.question is None and got.kept == ()


def test_an_accepted_suggestion_that_the_question_does_not_name_keeps_the_file(tmp_path, git_environ):
    folder = sub(tmp_path, "q")
    file = put(folder, with_status(ask(folder, context="The value is wrong."), QuestionStatus.ACCEPTED))
    got = grant_of(tmp_path, git_environ, folder, record(file))
    assert got.tests == () and got.files == ()
    [(path, why)] = got.kept
    assert path == WIDGET and "the question Q-001 does not" in why


def test_an_answer_that_names_a_file_without_an_own_test_grants_nothing(tmp_path, git_environ):
    folder = sub(tmp_path, "q")
    file = answered(folder, answer="Edit `tests/test_legacy.py`.")
    got = grant_of(tmp_path, git_environ, folder, record(file))
    assert got.tests == () and got.files == () and got.kept == ()


def test_a_parents_record_does_not_grant_a_fix_units_question(tmp_path, git_environ):  # SCN-IMP-677
    folder = sub(tmp_path, "q")
    file = answered(folder)
    assert grant_of(tmp_path / "a", git_environ, folder, record(file), fix_unit="A-fix-1").tests == ()
    got = grant_of(tmp_path / "b", git_environ, folder, record(file, fix_unit="A-fix-1"), fix_unit="A-fix-1")
    assert got.tests == OWN_TESTS and got.question == "Q-001"


def test_a_delegates_record_grants_a_fix_unit_nothing_either(tmp_path, git_environ):  # SCN-IMP-677
    folder = sub(tmp_path, "q")
    file = put(folder, with_status(ask(folder), QuestionStatus.ACCEPTED))
    for n, fix_unit in enumerate((None, "A-fix-1")):
        records = [record(file, by="delegate", fix_unit=fix_unit)]
        assert grant_of(tmp_path / str(n), git_environ, folder, *records, fix_unit=fix_unit).tests == ()


def test_at_most_three_files_per_question_the_rest_is_kept(tmp_path, git_environ):
    repo, base = new_repo(sub_dir(tmp_path, "repo"), git_environ, {"README.md": "x\n"})
    repo.git("checkout", "-q", "-b", "unit")
    names = ("a", "b", "c", "d")
    repo.write({f"tests/test_{n}.py": f"def test_{n}():\n    assert 0\n" for n in names})
    red = repo.commit("red A", task="A", tdd="red")
    events = [
        ev(1, "task.red_ok", task="A", base=base, tests=[f"tests.test_{n}::test_{n}" for n in names]),
        ev(2, "task.red_committed", task="A", base=base, sha=red),
    ]
    folder = sub(tmp_path, "q")
    file = answered(folder, answer="Correct " + " ".join(f"tests/test_{n}.py" for n in reversed(names)))
    got = red_grant(grant_wb(repo, events, folder), TASK, TestReport({}), events=[*events, record(file)])
    assert got.files == tuple(f"tests/test_{n}.py" for n in "abc")
    assert [p for p, _ in got.kept] == ["tests/test_d.py"] and "more than 3 paths named by Q-001" in got.kept[0][1]
    assert MAX_PATHS_PER_QUESTION == 3


def test_no_count_cap_and_the_named_tests_keep_theirs(tmp_path, git_environ):  # SCN-IMP-661
    nine = "".join(f"def test_n{i}():\n    assert 0\n\n\n" for i in range(9))
    repo, base = new_repo(sub_dir(tmp_path, "repo"), git_environ, {"README.md": "x\n"})
    repo.git("checkout", "-q", "-b", "unit")
    repo.write({WIDGET: nine})
    red = repo.commit("red A", task="A", tdd="red")
    events = [
        ev(1, "task.red_ok", task="A", base=base, tests=[f"tests.test_widget::test_n{i}" for i in range(9)]),
        ev(2, "task.red_committed", task="A", base=base, sha=red),
    ]
    folder = sub(tmp_path, "q")
    got = red_grant(grant_wb(repo, events, folder), TASK, TestReport({}), events=[*events, record(answered(folder))])
    assert len(got.tests) == 9 and got.kept == ()
    assert MAX_NAMED_TESTS == 5


def test_the_grant_of_a_second_question_is_listed_apart(tmp_path, git_environ):
    folder = sub(tmp_path, "q")
    raise_questions(
        folder, "add-x",
        [NewQuestion("one", QuestionKind.TECHNICAL, ("A",), CONTEXT, "now"),
         NewQuestion("two", QuestionKind.TECHNICAL, ("A",), CONTEXT, "now")],
        redactor=Redactor({}),
    )  # fmt: skip
    file = QuestionsFile.load(folder / "questions.md")
    for qid in ("Q-001", "Q-002"):
        file = file.set_status(qid, QuestionStatus.ANSWERED)
        body = file.get(qid).answer.body
        file = QuestionsFile.parse(file.data[: body.end] + f"Edit {WIDGET}.\n".encode() + file.data[body.end :])
    (folder / "questions.md").write_bytes(file.data)
    repo, events = own_repo(sub_dir(tmp_path, "repo"), git_environ)
    records = [
        replace(record(file), data={"id": q, "by": "human", "answer_sha256": answer_sha256(file.get(q))}, seq=60 + i)
        for i, q in enumerate(("Q-001", "Q-002"))
    ]
    got = red_grant(grant_wb(repo, events, folder), TASK, BASE_REPORT, events=[*events, *records])
    assert [g.question for g in got.grants] == ["Q-001", "Q-002"] and got.question == "Q-001, Q-002"
    assert got.tests == OWN_TESTS and got.files == (WIDGET,)


# ---- nothing eligible: no git, no AST (review decision 5) ----


class NoGit:
    """A git that fails the test when anything asks it for something."""

    def __getattr__(self, name):
        raise AssertionError(f"red_grant asked git for {name}")


SHA = "0123456789abcdef0123456789abcdef01234567"
RED_STEP = [
    ev(1, "task.red_ok", task="A", base=SHA, tests=["tests.test_widget::test_own"]),
    ev(2, "task.red_committed", task="A", base=SHA, sha=SHA),
]  # a window whose red commit only git can place


def stub_wb(folder, tmp_path):
    tasks = [Task("A", "A", "A", False, " ", 0, 3, 3)]
    return SimpleNamespace(
        ref=SimpleNamespace(path=folder), provider=SimpleNamespace(tasks=lambda ref: tasks),
        git=NoGit(), worktree=tmp_path, event_context={}, cfg=None, ledger_rel="x/y/z/ledger",
    )  # fmt: skip


def test_nothing_eligible_returns_before_any_git_or_ast_work(tmp_path):
    folder = sub(tmp_path, "q")
    file = answered(folder)
    wb = stub_wb(folder, tmp_path)
    assert red_grant(wb, TASK, BASE_REPORT, events=RED_STEP).grants == ()  # no record of the answer
    assert red_grant(wb, TASK, BASE_REPORT, events=[*RED_STEP, record(file, digest="0" * 64)]).grants == ()
    wb.ref = SimpleNamespace(path=sub(tmp_path, "empty"))  # no questions file at all
    assert red_grant(wb, TASK, BASE_REPORT, events=[*RED_STEP, record(file)]).grants == ()


def test_an_eligible_answer_still_asks_git_for_the_own_tests(tmp_path):
    folder = sub(tmp_path, "q")
    file = answered(folder)
    with pytest.raises(AssertionError, match="red_grant asked git"):
        red_grant(stub_wb(folder, tmp_path), TASK, BASE_REPORT, events=[*RED_STEP, record(file)])
