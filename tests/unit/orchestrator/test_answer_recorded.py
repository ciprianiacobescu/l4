# ruff: noqa: F811
"""answer-red-edit 1.1 (L4-QMD-012, SCN-QMD-32..39): a run records an answer before it acts on it. The answer commit
that a person pushes while the run works is merged at the next push (L4-RACE-001); the rule of the run's start
(`Clarifier.reenter`, for a fix unit the body of `fixloop._reenter`) is applied right after that merge and before each
selection of the next task. `l4 run` with a scripted fake agent and a real bare origin; the cases that need the run's
ledger open and its worktree in the state a merge leaves call the real `Orchestrator` of such a run just before
`close()`."""

import json

import pytest

from l4 import services
from l4.agents.fake import Step
from l4.clarifier.clarifier import Clarifier, Reentry
from l4.clarifier.ports import ClarifyOutcome
from l4.orchestrator import Orchestrator
from l4.redact import Redactor
from l4.specs.questions import (
    QuestionsFile,
    QuestionStatus,
    answer_sha256,
    blocked_tasks,
)
from l4.state.fold import fold
from l4.state.ledger import read_ledger
from l4.state.pending import failed_push_tail

from ..conftest import UNIT
from ..implementer.conftest import IMPL, KNOWN, STUB, TESTS, UNKNOWN, blocked_step, green_step, red_step, result
from ..verifier.conftest import valid_spec  # noqa: F401
from ..verifier.test_ladder_fix import FIX_UNIT, chore_fix, noqa_green
from .conftest import BRANCH, UNIT_DIR, new_origin_main
from .test_answer_push_merge import Person, person  # noqa: F401
from .test_reentry import QUESTION, SHOUT_TEST, TWO_TASKS

QUESTIONS = f"{UNIT_DIR}/questions.md"
ANSWER = "Round half up."
CLARIFIER = {"clarifier": ["judge"]}

# task 1.2 first (task 1.1 is held by Q-001), then task 1.1 after the answer. A red step writes tests and stubs (the
# harness stub-ifies a new function); a green step writes the implementation.
TOTAL = "def total(prices: list[float]) -> float:\n    return round(sum(prices), 2)\n"
SHOUT = "\n\ndef shout(name):\n    return name.upper()\n"


def second_red(base: str = TOTAL) -> Step:
    return Step(
        writes={"tests/test_shout.py": SHOUT_TEST, "src/pytdd/pricing.py": base + SHOUT},
        structured=result("red", task_ids=["1.2"]),
    )  # fmt: skip


def second_green(base: str = TOTAL, **over: object) -> Step:
    return Step(writes={"src/pytdd/pricing.py": base + SHOUT}, structured=result("green", task_ids=["1.2"]), **over)


FIRST_RED = Step(
    writes={"tests/test_discount.py": TESTS, "src/pytdd/pricing.py": STUB + SHOUT},
    structured=result("red", tests_added=["tests/test_discount.py::test_known_code"], criteria_ids=[KNOWN, UNKNOWN]),
)


def first_green() -> Step:
    return Step(writes={"src/pytdd/pricing.py": IMPL + SHOUT}, structured=result("green"))


def answered(text: str = QUESTION, answer: str = ANSWER) -> str:
    """`questions.md` with Q-001 answered by hand, as a person's commit leaves it."""
    return (
        text.replace("- **Status:** open", "- **Status:** answered")
        .replace("| Q-001 | open |", "| Q-001 | answered |")
        .replace("<!-- write below this line -->", f"<!-- write below this line -->\n{answer}")
    )


def digest_of(text: str, qid: str = "Q-001") -> str:
    question = QuestionsFile.parse(text.encode()).get(qid)
    assert question is not None
    digest = answer_sha256(question)
    assert digest is not None
    return digest


class Mirror:
    """What the mirror of the forge sees at each sync: the questions the ledger on disk says are open."""

    def __init__(self, ctx, on_phase: dict[str, object] | None = None) -> None:
        self.ctx, self.on_phase = ctx, on_phase or {}
        self.calls: list[tuple[str | None, tuple[str, ...], bool]] = []

    def sync(self, phase, notes=None) -> None:
        events = read_ledger(self.ctx.services.ref.path).events
        state = fold(events, self.ctx.services.ref.id)
        self.calls.append((phase, tuple(state.questions.open), any(e.type == "push.merged" for e in events)))
        if phase in self.on_phase:
            self.on_phase.pop(phase)()  # type: ignore[operator]  # a person's push at this moment, once


def index_of(events: list[dict], kind: str, **where: object) -> int:
    hits = [i for i, e in enumerate(events) if e["type"] == kind and all(e.get(k) == v for k, v in where.items())]
    assert hits, f"no {kind} {where} in {[e['type'] for e in events]}"
    return hits[0]


@pytest.fixture
def two_tasks(tdd_repo, raw) -> None:
    new_origin_main(tdd_repo, raw, {f"{UNIT_DIR}/tasks.md": TWO_TASKS, QUESTIONS: QUESTION})


# --- SCN-QMD-32, SCN-QMD-33 --------------------------------------------------------------------------------------


def answered_on_origin(tdd, raw, answer: str = ANSWER) -> str:
    """The `questions.md` that the run pushed so far, with Q-001 answered by hand (what a person's commit holds)."""
    file = QuestionsFile.parse(raw(tdd.origin, "show", f"{BRANCH}:{QUESTIONS}").encode())
    file = file.set_status("Q-001", QuestionStatus.ANSWERED)
    body = file.get("Q-001").answer.body  # type: ignore[union-attr]
    return (file.data[: body.end] + answer.encode() + b"\n" + file.data[body.end :]).decode()


def test_an_answer_merged_during_the_run_is_recorded_before_the_task_it_held_starts(
    run_l4, install_hooks, tdd_repo, raw, person
):
    """SCN-QMD-32: task 1.1 blocks on Q-001 and the run goes on with task 1.2 (a clarifier that leaves the question
    open); the person answers while task 1.2 works, and the push after its green merges the commit."""
    new_origin_main(tdd_repo, raw, {f"{UNIT_DIR}/tasks.md": TWO_TASKS})
    mirrors: list[Mirror] = []
    install_hooks(
        clarify=lambda ctx: ClarifyOutcome("implementing", 0),
        mirror=lambda ctx: mirrors.append(Mirror(ctx)) or mirrors[-1],
    )  # fmt: skip
    pushed: dict[str, str] = {}

    def answer_now(request: object) -> None:
        pushed["text"] = answered_on_origin(tdd_repo, raw)
        person.push({QUESTIONS: pushed["text"]})(request)

    run = run_l4(
        [blocked_step(), second_red(), second_green(on_start=answer_now), FIRST_RED, first_green()], roles=CLARIFIER
    )
    assert run.code == 0, run.adapter.requests[-1].prompt[-500:]
    events = run.ledger()
    assert [e["id"] for e in run.events("question.raised")] == ["Q-001"]
    [merged] = run.events("push.merged")
    assert merged["paths"] == [QUESTIONS]
    [recorded] = run.events("question.answered")
    assert (recorded["id"], recorded["by"], recorded["answer_sha256"]) == ("Q-001", "human", digest_of(pushed["text"]))
    assert "fix_unit" not in recorded
    record = index_of(events, "question.answered", id="Q-001")
    starts = [i for i, e in enumerate(events) if e["type"] == "task.started" and e["task"] == "1.1"]
    assert len(starts) == 2 and index_of(events, "push.merged") < record < starts[-1]  # the second start follows it
    # the mirror that the push after the merge syncs reads the ledger: the question was open before it and is not now
    assert any("Q-001" in open_ and not merged_ for _, open_, merged_ in mirrors[0].calls)
    assert any(merged_ for _, _, merged_ in mirrors[0].calls)
    assert not any("Q-001" in open_ for _, open_, merged_ in mirrors[0].calls if merged_)
    # the next run's start finds the record and writes nothing for it
    again = run_l4([])
    assert again.code == 0 and len(again.events("question.answered")) == 1


def test_the_loop_of_the_unit_records_an_answer_before_it_selects_a_task(run_l4, tdd_repo, raw, monkeypatch):
    """SCN-QMD-33: Q-001 is answered in the work tree and the ledger holds no record of it (the start's record is
    switched off here, as when no merge callback ran): the loop records it before it selects the task it held."""
    new_origin_main(tdd_repo, raw, {f"{UNIT_DIR}/tasks.md": TWO_TASKS, QUESTIONS: answered()})
    real, calls = Clarifier.reenter, []

    def reenter(self, tasks, *, refresh_index=True):
        calls.append(tasks)
        if len(calls) == 1:  # the run's start
            return Reentry((), (), (), ())
        return real(self, tasks, refresh_index=refresh_index)

    monkeypatch.setattr(Clarifier, "reenter", reenter)
    run = run_l4([red_step(), green_step(), second_red(IMPL), second_green(IMPL)])
    assert run.code == 0, run.adapter.requests[-1].prompt[-500:]
    events = run.ledger()
    [recorded] = run.events("question.answered")
    assert (recorded["id"], recorded["by"]) == ("Q-001", "human")
    assert index_of(events, "question.answered", id="Q-001") < index_of(events, "task.started", task="1.1")


# --- the record step of a run whose ledger is open: the work tree is what a merge leaves ----------------------------


class Open:
    """The `Orchestrator` of a real run, handed to `check` just before its `close()`: the ledger takes events and the
    work tree holds the unit as the run left it. `check` must not raise: its error is kept for the test to show."""

    def __init__(self, monkeypatch, check) -> None:
        self.error: BaseException | None = None
        self.box: dict[str, object] = {}
        original = Orchestrator.close

        def close(orch, exit_code, *, failing):
            try:
                check(orch, self.box)
            except BaseException as exc:  # noqa: BLE001 - shown by `done()`
                self.error = exc
            return original(orch, exit_code, failing=failing)

        monkeypatch.setattr(Orchestrator, "close", close)

    def done(self) -> dict[str, object]:
        if self.error is not None:
            raise self.error
        assert self.box, "close() was not reached"
        return self.box


def events_of(orch: Orchestrator, kind: str) -> list[dict]:
    return [{"type": e.type, **e.data} for e in read_ledger(orch.services.ref.path).events if e.type == kind]


def unit_rel(orch: Orchestrator) -> str:
    return orch.services.ref.path.resolve().relative_to(orch.services.worktree.resolve()).as_posix()


def edit_question(orch: Orchestrator, qid: str, *, status: QuestionStatus, answer: str = "") -> str:
    """The unit's `questions.md` in the work tree with `qid` set to `status` and an answer, as a merge leaves it."""
    path = orch.services.ref.path / "questions.md"
    file = QuestionsFile.load(path)
    assert file is not None
    file = file.set_status(qid, status)
    if answer:
        body = file.get(qid).answer.body  # type: ignore[union-attr]
        file = QuestionsFile.parse(file.data[: body.end] + answer.encode() + b"\n" + file.data[body.end :])
    file.save(path)
    return answer


def test_a_fix_units_answer_is_recorded_under_the_fix_unit_and_the_units_own_record_is_untouched(
    run_l4, valid_spec, monkeypatch
):
    """SCN-QMD-34: the fix unit's Q-001 is answered by a merge; the record carries `fix_unit` and folds as
    `<fix unit>/Q-001`; the unit's own `questions.md` is not read (no `Clarifier.reenter`)."""
    monkeypatch.setitem(services.HOOKS, "verify", "l4.verifier.ladder:verify_hook")
    blocked = chore_fix(
        status="blocked",
        questions=[{"title": "Which flag?", "context": "two ways", "kind": "technical", "options": ["a", "b"]}],
    )
    reenters: list[object] = []
    real = Clarifier.reenter
    monkeypatch.setattr(
        Clarifier, "reenter", lambda self, *a, **k: reenters.append(1) or real(self, *a, **k)
    )  # fmt: skip

    def check(orch: Orchestrator, box: dict) -> None:
        fix = orch.services.ref.path.parent / FIX_UNIT
        path = fix / "questions.md"
        file = QuestionsFile.load(path)
        assert file is not None
        file = file.set_status("Q-001", QuestionStatus.ANSWERED)
        body = file.get("Q-001").answer.body  # type: ignore[union-attr]
        QuestionsFile.parse(file.data[: body.end] + b"Use the second option.\n" + file.data[body.end :]).save(path)
        before = len(reenters)
        root = orch.services.worktree.resolve()
        rel = (fix.resolve().relative_to(root) / "questions.md").as_posix()
        box["recorded"] = orch._record_answers((rel,))
        box["calls"] = len(reenters) - before
        box["again"] = orch._record_answers((rel,))
        box["answered"] = [e for e in events_of(orch, "question.answered")]
        state = fold(read_ledger(orch.services.ref.path).events, orch.services.ref.id)
        box["open"], box["folded"] = list(state.questions.open), list(state.questions.answered)

    seen = Open(monkeypatch, check)
    first = run_l4([red_step(), noqa_green(), blocked])
    assert first.code == 11
    box = seen.done()
    assert box["recorded"] is True and box["again"] is False
    [event] = box["answered"]  # type: ignore[misc]
    assert (event["id"], event["fix_unit"], event["by"]) == ("Q-001", FIX_UNIT, "human")
    assert f"{FIX_UNIT}/Q-001" in box["folded"] and f"{FIX_UNIT}/Q-001" not in box["open"]  # type: ignore[operator]
    assert box["calls"] == 0  # the unit's own file is left alone


def question_file(*sections: str) -> str:
    """A `questions.md` of hand-written sections (ids Q-005..), each blocking task 1.1."""
    rows = "".join(
        f"| {qid} | {status} | 1.1 | {kind} | {title} |\n" for qid, status, kind, title, _ in sections_of(sections)
    )
    body = "".join(
        f"## {qid}: {title}\n\n- **Status:** {status}\n- **Blocking tasks:** 1.1\n- **Kind:** {kind}\n"
        "- **Asked:** a human\n\n"
        f"### Context\nx\n\n### Answer\n<!-- write below this line -->\n{answer}\n\n"
        for qid, status, kind, title, answer in sections_of(sections)
    )
    return (
        "# Questions\n\n<!-- l4:index:start -->\n| ID | Status | Blocking | Kind | Question |\n"
        f"|----|--------|----------|------|----------|\n{rows}<!-- l4:index:end -->\n\n---\n\n{body}"
    )


def sections_of(sections: tuple[str, ...]) -> list[tuple[str, str, str, str, str]]:
    return [tuple(s.split("|")) for s in sections]  # type: ignore[misc]


def write_questions(orch: Orchestrator, text: str) -> None:
    (orch.services.ref.path / "questions.md").write_text(text)


def test_a_draft_a_harness_answer_and_an_unreadable_section_are_not_recorded_and_free_no_task(
    run_l4, two_tasks, monkeypatch
):
    """SCN-QMD-35: Q-005 is a draft under Status `open`, Q-006 a `harness` question answered `no thanks`, Q-007 a
    section that the parse cannot read (a fence that never closes): nothing is recorded but one
    `question.unsubmitted_answer`."""

    def check(orch: Orchestrator, box: dict) -> None:
        text = (
            question_file("Q-005|open|product|A draft?|Round half up?", "Q-006|answered|harness|A check?|no thanks")
            + "```\n## Q-007: hidden\n"
        )
        write_questions(orch, text)
        file = QuestionsFile.load(orch.services.ref.path / "questions.md")
        assert file is not None and file.unreadable_ids == ("Q-007",)
        box["recorded"] = orch._record_answers()
        box["again"] = orch._record_answers()
        box["answered"] = events_of(orch, "question.answered")
        box["drafts"] = events_of(orch, "question.unsubmitted_answer")
        box["held"] = blocked_tasks(file.questions, ["1.1"], file.unreadable_ids)

    seen = Open(monkeypatch, check)
    run_l4([second_red(), second_green()])
    box = seen.done()
    assert box["recorded"] is False and box["again"] is False
    assert [e for e in box["answered"] if e["id"] in ("Q-005", "Q-006", "Q-007")] == []  # type: ignore[union-attr]
    assert [e["id"] for e in box["drafts"]] == ["Q-005"]  # type: ignore[union-attr]  # once, not once per call
    assert box["held"] == frozenset({"1.1"})  # the three tasks stay held: the selection starts none of them


def test_a_models_answer_is_recorded_with_its_real_actor_and_none_is_human(run_l4, two_tasks, monkeypatch):
    """SCN-QMD-36: `answered-by-clarifier`, a delegate's answer that the ledger holds, and an agent's answer written by
    `l4 questions` are recorded as `clarifier`, `delegate` and `agent`; no record says `human`."""

    def check(orch: Orchestrator, box: dict) -> None:
        text = question_file(
            "Q-005|open|technical|By the clarifier?|", "Q-006|open|technical|By the delegate?|",
            "Q-007|open|technical|By an agent?|",
        )  # fmt: skip
        write_questions(orch, text)
        path = orch.services.ref.path / "questions.md"
        file = QuestionsFile.load(path)
        assert file is not None
        file = file.set_suggestion("Q-005", "Use cents.", redactor=Redactor({}))
        file = file.set_status("Q-005", QuestionStatus.ANSWERED_BY_CLARIFIER)
        file.save(path)
        edit_question(orch, "Q-006", status=QuestionStatus.ANSWERED, answer="Use dollars.")
        edit_question(orch, "Q-007", status=QuestionStatus.ANSWERED, answer="Use euros.")
        current = QuestionsFile.load(path)
        assert current is not None
        orch.services.ledger.append(
            "question.answered", id="Q-006", by="delegate", answer_sha256=answer_sha256(current.get("Q-006")),
            profile="p", model="m", cli="c",
        )  # fmt: skip
        git = orch.services.git
        git.run("add", "--", str(path))
        message = (
            "answer Q-007 (add-discount-codes): By an agent?\n\nStatus: answered\n"
            "By: t (agent: CLAUDECODE)\nVia: l4 questions\n[skip ci]\n"
        )
        git.run("-c", "user.name=t", "-c", "user.email=t@x", "commit", "-q", "-m", message, "--", str(path))
        box["recorded"] = orch._record_answers()
        box["answered"] = events_of(orch, "question.answered")

    seen = Open(monkeypatch, check)
    run_l4([second_red(), second_green()])
    box = seen.done()
    by = {e["id"]: e for e in box["answered"] if e["id"] in ("Q-005", "Q-006", "Q-007")}  # type: ignore[union-attr]
    assert {k: v["by"] for k, v in by.items()} == {"Q-005": "clarifier", "Q-006": "delegate", "Q-007": "agent"}
    assert by["Q-007"]["marker"] == "CLAUDECODE"
    assert len([e for e in box["answered"] if e["id"] == "Q-006"]) == 1  # type: ignore[union-attr]  # the record is kept
    assert not any(e["by"] == "human" for e in by.values())


def test_an_answer_edited_after_a_prompt_carried_it_is_an_override_not_a_new_answer(run_l4, two_tasks, monkeypatch):
    """SCN-QMD-37: `question.override{id, previous_sha256, answer_sha256}`, no `question.answered` of the new text."""

    def check(orch: Orchestrator, box: dict) -> None:
        write_questions(orch, question_file("Q-005|open|product|Which rate?|"))
        edit_question(orch, "Q-005", status=QuestionStatus.ANSWERED, answer="Round half up.")
        path = orch.services.ref.path / "questions.md"
        old = answer_sha256(QuestionsFile.load(path).get("Q-005"))  # type: ignore[union-attr]
        orch.services.ledger.append("question.answered", id="Q-005", by="human", answer_sha256=old)
        orch.services.ledger.append("prompt.rendered", answers=[{"id": "Q-005", "answer_sha256": old}])
        write_questions(orch, question_file("Q-005|answered|product|Which rate?|Round half down."))
        new = answer_sha256(QuestionsFile.load(path).get("Q-005"))  # type: ignore[union-attr]
        box["old"], box["new"] = old, new
        box["recorded"] = orch._record_answers()
        box["answered"] = [e for e in events_of(orch, "question.answered") if e["id"] == "Q-005"]
        box["override"] = events_of(orch, "question.override")

    seen = Open(monkeypatch, check)
    run_l4([second_red(), second_green()])
    box = seen.done()
    [override] = box["override"]  # type: ignore[misc]
    assert (override["id"], override["previous_sha256"], override["answer_sha256"]) == ("Q-005", box["old"], box["new"])
    assert [e["answer_sha256"] for e in box["answered"]] == [box["old"]]  # type: ignore[union-attr]


# --- SCN-QMD-38 ---------------------------------------------------------------------------------------------------


def test_a_ledger_that_takes_no_more_events_gets_no_record_and_the_push_goes_on(
    run_l4, install_hooks, two_tasks, tdd_repo, raw, person
):
    """SCN-QMD-38: the person answers Q-001 after the run's last push but one; the final push of `close()` merges the
    commit after `ledger.finish`. No `push.merged`, no record, no exception; the next run's start records the answer."""
    text = answered()
    fire = person.push({QUESTIONS: text})
    install_hooks(
        mirror=lambda ctx: Mirror(ctx, {"awaiting_human": lambda: fire(None)})
    )  # fmt: skip
    first = run_l4([second_red(), second_green()])
    assert first.code == 11 and person.fired == 1
    assert first.raw(first.tdd.origin, "merge-base", "--is-ancestor", person.sha, BRANCH) == ""  # the answer is there
    assert first.events("push.merged") == [] and first.events("question.answered") == []
    second = run_l4([FIRST_RED, first_green()])
    assert second.code == 0
    [recorded] = second.events("question.answered")
    assert recorded["id"] == "Q-001" and recorded["answer_sha256"] == digest_of(text)


def test_a_record_that_no_push_carried_is_not_in_the_pending_ledger_of_a_failed_push():
    """SCN-QMD-38 (task 1.3): `failed_push_tail` keeps the lines the branch has, the money, the lock and the run's end,
    so a `question.answered` or `question.override` that only the local file holds is not published."""

    def line(seq: int, kind: str, **data: object) -> bytes:
        return (
            json.dumps({"ts": "2026-11-29T10:00:00Z", "run_id": "r-1", "unit": UNIT, "seq": seq, "type": kind, **data})
            + "\n"
        ).encode()

    local = (
        line(1, "run.started") + line(2, "push.merged", remote="ab", commits=1, paths=[QUESTIONS])
        + line(3, "question.answered", id="Q-001", by="human", answer_sha256="x" * 64)
        + line(4, "question.override", id="Q-002", previous_sha256="y" * 64, answer_sha256="z" * 64)
        + line(5, "budget.cost", usd=0.1) + line(6, "lock.released") + line(7, "run.finished", exit_code=1)
    )  # fmt: skip
    pushed = line(1, "run.started") + line(2, "push.merged", remote="ab", commits=1, paths=[QUESTIONS])
    tail = failed_push_tail(local, pushed, "the push of the unit branch failed: x")
    kinds = [json.loads(raw)["type"] for raw in tail.splitlines()]
    assert kinds == ["run.started", "push.merged", "budget.cost", "lock.released", "run.finished"]
    assert "question.answered" not in kinds and "question.override" not in kinds


# --- SCN-QMD-39 ---------------------------------------------------------------------------------------------------


def test_a_questions_file_that_cannot_be_loaded_records_nothing_and_breaks_no_push(
    run_l4, two_tasks, tdd_repo, raw, person, capsys
):
    """SCN-QMD-39: a person's commit leaves the unit's `questions.md` over the size limit (a symlink never reaches
    the callback: the push refuses a path that is not a regular file). The callback writes `guard.violation{rule:
    "questions file"}`, raises nothing, and the push goes on; the selection that follows raises the `SpecError` it
    raises today, so no task starts on an answer the run could not read."""
    huge = QUESTION + "\n" + ("x" * 80 + "\n") * (30 * 1024)  # over MAX_QUESTIONS_BYTES (2 MiB)
    run = run_l4([second_red(), second_green(on_start=person.push({QUESTIONS: huge}))])
    assert run.raw(run.tdd.origin, "merge-base", "--is-ancestor", person.sha, BRANCH) == ""  # the push went on
    [merged] = run.events("push.merged")
    assert merged["paths"] == [QUESTIONS]
    # the callback and the loop's record step before its selection both meet the file: one line for the run
    violations = [e for e in run.ledger() if e["type"] == "guard.violation" and e.get("rule") == "questions file"]
    [violation] = violations
    assert violation["path"] == QUESTIONS and violation["action"] == "ignored" and violation["reason"]
    assert run.events("question.answered") == []
    assert [e for e in run.ledger() if e["type"] == "task.started" and e["task"] == "1.1"] == []
    assert run.code != 0 and "questions.md" in capsys.readouterr().err  # the selection's own SpecError
