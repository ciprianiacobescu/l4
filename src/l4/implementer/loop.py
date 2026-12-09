"""One task from pending to done (SPEC L4-IMP-008): red, then green, with retries; blocked raises questions.

An attempt that fails a check counts against `implementer.max_task_attempts` of ITS phase (red, green and the
single phase each have their own budget: live M1.8 job 5561 left green one attempt after two failed reds). A red that
is committed does not need to be redone, so only green is retried after it. `partial` and `failed` results are
advisory (L4-IMP-005): the harness's own checks decide. A `blocked` result stops the task and becomes a question
in `questions.md`.
M1: implementer-tdd-loop 1.11 (skipping a blocked task for an independent one), 1.9 (repair prompt), identical-diff
and same-error detection, 1.24 (iteration cap), the "state your blocking questions" call for a stuck task.
"""

import contextlib
import logging
import os
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any, Literal

from l4 import deadline
from l4.agents.factory import Factory
from l4.availability.fallback import Constraint
from l4.config.schema import Profile, duration_seconds
from l4.gates.collection import ledger_excerpt
from l4.implementer.clauses import ClauseAsk
from l4.implementer.discrimination import _test_file
from l4.implementer.guardnotes import GuardNote, guard_note_text
from l4.implementer.guards import IGNORE_FILE_GLOBS
from l4.implementer.held import MAX_CONTEXT_BYTES, MAX_SUBJECTS, MIN_CONTEXT_BYTES, HeldCheck, held_question
from l4.implementer.held_patch import NearPass, write_held
from l4.implementer.result import ResultQuestion
from l4.implementer.tdd import (
    HANG_FRAME_CHARS,
    GreenOutcome,
    RedOutcome,
    _last_checkpoint,
    _ledger_events,
    fix_failure_text,
    resume_red,
    run_green,
    run_red,
    run_single,
    task_runs_e2e,
    unfreeze_for,
)
from l4.implementer.unfreeze import MAX_PATHS_PER_QUESTION, NOTE_PREFIX, forbidden_note, unfreeze_note
from l4.implementer.workbench import StallPlan, Workbench
from l4.security.protected import forbidden_rule, glob_match
from l4.specs.base import Task
from l4.specs.fixmark import chore_findings, chore_kind, chore_retakes
from l4.specs.paths import named_paths, names_path
from l4.specs.questions import (
    MAX_QUESTIONS_BYTES,
    QUESTIONS_FILENAME,
    NewQuestion,
    QuestionKind,
    QuestionsFile,
    edit_option,
    raise_questions,
)

log = logging.getLogger("l4.implementer")
MAX_HUNG_SHOWN = 3
REPAIR_EXHAUSTED_NOTE = (
    ". The repaired test may be right and the product code wrong: a person decides which of them is at fault"
)


@dataclass
class TaskOutcome:
    status: Literal["done", "blocked", "halt"]
    reason: str = ""
    question_ids: list[str] = field(default_factory=list)


def _questions(
    task: Task,
    questions: Sequence[ResultQuestion],
    summary: str,
    asked: str,
    red: RedOutcome | None = None,
    unit: str | None = None,
    chore_unit: str | None = None,
    guard_notes: Sequence[GuardNote] = (),
    forbidden: Sequence[str] = (),
    exists: Callable[[str], bool] = lambda path: True,
    clauses: Sequence[ClauseAsk] = (),
    notes: Sequence[str] = (),
    chore_kind: str = "fix",
) -> list[NewQuestion]:
    """The agent's questions, bound to this task (its own `blocking_tasks` are repository-influenced text and are not
    trusted), then one question for each new `unasserted` entry (`clauses`, L4-IMP-095). A blocked step without any
    question still has to reach a human, so one is made from its summary.
    `red` is set for a green step: a technical question then ends with the harness's note on how a frozen test or
    support file is unfrozen (W-C3, D7). `notes` (L4-IMP-102): harness notes (the failure text of a fix chore's tests,
    why the previous attempt was rejected) that go into every question's own `### Harness notes` subsection, not into
    its Context: what an accepted suggestion may unfreeze is judged against the title, Context and Options, and text
    that came from a test's output must not widen it. The note of the case (the fix chore's, the unfreeze note) stays
    last in the Context (SCN-IMP-398)."""
    note_text = "\n\n".join(n for n in notes if n)

    if not questions and not clauses:
        return [
            NewQuestion(
                title=f"Task {task.key} is blocked",
                kind=QuestionKind.AMBIGUOUS,
                blocking_tasks=(task.key,),
                context=summary or "The implementer reported blocked without a question.",
                asked=asked,
                notes=note_text,
            )  # fmt: skip
        ]
    own = [
        NewQuestion(
            title=q.title,
            kind=QuestionKind(q.kind),
            blocking_tasks=(task.key,),
            context=_with_note(q, red, unit, chore_unit, guard_notes, forbidden, exists, chore_kind),
            asked=asked,
            notes=note_text,
            options=tuple(q.options),
        )  # fmt: skip
        for q in questions
    ]
    ask = [
        NewQuestion(
            title=c.question.title,
            kind=QuestionKind.AMBIGUOUS,
            blocking_tasks=(task.key,),
            context=c.question.context,
            asked=asked,
            notes=note_text,
            criteria=(c.known,) if c.known is not None else (),
        )  # fmt: skip
        for c in clauses
    ]
    return [*own, *ask]


def chore_question_note(unit: str | None, kind: str = "fix") -> str:
    """What the harness adds to a technical question of a blocked fix chore (ci-evidence D11): an answer cannot free a
    test or support file in a fix task, so the question must not wait for one. `unit` is the unit that asked (a fix
    unit in a real run): `l4 retry` would be refused for it, so the way on is the answer, which D13 resolves to the
    parent's branch."""
    answer = (
        f'l4 questions answer Q-NNN --unit {unit} --text "..."'
        if unit
        else 'l4 questions answer Q-NNN --unit <fix unit> --text "..."'
    )
    if kind == "tests":  # L4-IMP-111: a test chore adds tests, so it says what it may keep
        return (
            f"{NOTE_PREFIX} this is a fix task. It adds tests: a new test file, and new tests appended to a test file "
            "a red step of this unit wrote, are kept; an edit of any other existing test file, or of a test-support "
            "file (`conftest.py`, a fixture), is put back whatever the answer says; a missing check can go into a new "
            "test file. Otherwise a person must commit the change on the unit branch themselves, then answer this "
            f"question (`{answer}`)."
        )
    return (
        f"{NOTE_PREFIX} this is a fix task. It cannot unfreeze a test or test-support file (a test, `conftest.py`, a "
        "fixture), whatever the answer says: a fix step's change to one is put back. A person must commit the change "
        f"on the unit branch themselves, then answer this question (`{answer}`)."
    )


def forbidden_found(
    question: ResultQuestion,
    guard_notes: Sequence[GuardNote],
    forbidden: Sequence[str],
    exists: Callable[[str], bool] = lambda path: True,
    frozen: Sequence[str] = (),
) -> list[tuple[str, str]]:
    """(path, glob) of the paths under `odd.forbidden_paths` that make the forbidden note replace the unfreeze note,
    each once, at most `MAX_PATHS_PER_QUESTION` (forbidden-path-intake D5).
    (a) This attempt's guards removed one: it, and the missing paths the question names.
    (b) No removal: the missing paths the question names, unless its first option names a frozen file (the question
    is then about that test; a mention of an existing forbidden file does not change what an answer can do).
    `exists`: whether the unit worktree has a path."""
    removed = [(note.path, note.rule) for note in guard_notes if note.forbidden]
    text = "\n".join((question.title, question.context, *question.options))
    missing = [
        (path, rule)
        for path in named_paths(text, ("**",))
        if (rule := forbidden_rule(path, forbidden)) is not None and not exists(path)
    ]
    if not removed and any(names_path(question.options[0], path) for path in frozen if question.options):
        return []
    return list(dict.fromkeys([*removed, *missing]))[:MAX_PATHS_PER_QUESTION]


def _with_note(
    question: ResultQuestion,
    red: RedOutcome | None,
    unit: str | None,
    chore_unit: str | None = None,
    guard_notes: Sequence[GuardNote] = (),
    forbidden: Sequence[str] = (),
    exists: Callable[[str], bool] = lambda path: True,
    chore_kind: str = "fix",
) -> str:
    """The question's Context: its own text and the note of the case, last."""
    text_of = question.context
    frozen = [*_frozen_paths(red), *_frozen_ignore(red)] if red is not None else []
    if question.kind == QuestionKind.TECHNICAL.value and (
        found := forbidden_found(question, guard_notes, forbidden, exists, frozen)
    ):
        note = forbidden_note(found, unit=unit)  # no answer lifts the guard: not the unfreeze note, nor the fix chore's
        return f"{text_of}\n\n{note}" if text_of else note
    if chore_unit and question.kind == QuestionKind.TECHNICAL.value:
        note = chore_question_note(chore_unit, chore_kind)
        return f"{text_of}\n\n{note}" if text_of else note
    if red is None or question.kind != QuestionKind.TECHNICAL.value:
        return text_of
    suggested = bool(question.options) and _edit_of(question.options[0]) is not None
    text = "\n".join((question.title, question.context, *question.options))
    note = unfreeze_note(text, _frozen_paths(red), ignore=_frozen_ignore(red), suggested=suggested, unit=unit)
    return f"{text_of}\n\n{note}" if text_of else note


def _edit_of(option: str) -> str | None:
    """`edit_option` of an option as `questions.md` keeps it: on one line, every run of whitespace (a tab, a
    non-breaking space, a line break) one space (`_one_line`). The suggestion, the note and what `accept` takes then
    read the same text (L4-IMP-004, L4-QMD-008)."""
    return edit_option(" ".join(option.split()))


def _suggest_edits(wb: Workbench, ids: Sequence[str], batch: Sequence[NewQuestion]) -> None:
    """A technical question whose first option is "Edit `<path>`: <change>" (`green.md`, M1.12 F2), or the same with
    the path bare (`edit_option`, L4-IMP-004), carries it as its suggested answer in the backticked form, so that one
    `accepted` by the owner is the whole answer: the unfreeze of M1.10 C2 then reads the file from the suggestion and
    from the question, and no human has to write the edit."""
    path = wb.ref.path / QUESTIONS_FILENAME
    file = QuestionsFile.load(path)
    if file is None:
        return
    changed = False
    for qid, question in zip(ids, batch, strict=True):
        edit = _edit_of(question.options[0]) if question.options else None
        if question.kind is QuestionKind.TECHNICAL and edit is not None:
            file = file.set_suggestion(qid, edit, redactor=wb.redactor)
            changed = True
    if changed:
        file.save(path)


def _raise_blocked(
    wb: Workbench, task: Task, questions: Sequence[ResultQuestion], summary: str, step: int,
    red: RedOutcome | None = None, chore_unit: str | None = None, clauses: Sequence[ClauseAsk] = (),
    phase: str = "", notes: Sequence[str] = (), chore_kind: str = "fix",
) -> list[str]:  # fmt: skip
    stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%MZ")
    asked = f"{stamp} by {wb.selected.profile_name}, run {wb.run_id}, task {task.key}"
    batch = _questions(
        task, questions, summary, asked, red, wb.ref.name, chore_unit, wb.guard_notes, wb.protected.odd_forbidden,
        lambda path: os.path.lexists(wb.worktree / path), clauses, notes, chore_kind,
    )  # fmt: skip
    ids = raise_questions(wb.ref.path, wb.ref.name, batch, redactor=wb.redactor)
    _suggest_edits(wb, ids, batch)
    clause_of = dict(zip(ids[len(batch) - len(clauses) :], clauses, strict=True))  # the clauses' questions come last
    for qid, question in zip(ids, batch, strict=True):
        chore = {"chore": True} if chore_unit and question.kind is QuestionKind.TECHNICAL else {}
        # `chore`: a blocked fix chore's technical question, which carries the fix-task note (L4-DLG-025)
        ask = clause_of.get(qid)
        which = (
            {
                "clause": {
                    "criterion": ask.criterion,
                    "phase": phase,
                    **({"text_sha": ask.text_sha} if ask.text_sha else {}),
                }
            }
            if ask is not None
            else {}
        )
        wb.emit(
            "question.raised", id=qid, task=task.key, kind=question.kind.value, title=question.title, **chore, **which,
            **wb.asker(),
        )  # fmt: skip
    wb.commit(
        f"docs({wb.ref.name}): questions [skip ci]", task=task.key, attempt=step, phase="blocked", tdd=None,
        paths=[f"{wb.unit_rel}/{QUESTIONS_FILENAME}"],
    )  # fmt: skip
    wb.push()
    return ids


def _raise_held(wb: Workbench, task: Task, held: HeldCheck, step: int) -> list[str]:
    """The question of a check L4 could not decide (L4-IMP-063): one `harness` question that blocks the task, the
    `question.raised` event that names the check and its subjects, and `check.inconclusive` with the evidence. Committed
    and pushed like a blocked task's questions; no attempt is counted."""
    stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%MZ")
    asked = f"{stamp} by {wb.selected.profile_name}, run {wb.run_id}, task {task.key}"
    saved, digests = write_held(wb, held)  # the step's changes, kept for an `accept` to replay (L4-IMP-065)
    if not saved:  # a refusal, or a step that could not be read back: only `retry` is offered
        held = replace(held, patch=None)
        digests = {"saved": False}
    elif held.check == "repair":  # what the verifier compares the accepted commit with (L4-VER-073)
        digests = {**digests, "repair_blobs": {path: [before, after] for path, before, after in held.blobs}}
    size = (wb.ref.path / QUESTIONS_FILENAME).stat().st_size if (wb.ref.path / QUESTIONS_FILENAME).is_file() else 0
    room = MAX_QUESTIONS_BYTES * 3 // 4 - size  # questions.md is read up to MAX_QUESTIONS_BYTES: never grow past it
    limit = max(MIN_CONTEXT_BYTES, min(MAX_CONTEXT_BYTES, room // 2))
    question = held_question(held, {c.id: c for c in wb.provider.criteria(wb.ref)}, asked, limit=limit)
    [qid] = raise_questions(wb.ref.path, wb.ref.name, [question], redactor=wb.redactor)
    redact = wb.redactor.redact_text
    tests = list(held.tests[:MAX_SUBJECTS])
    wb.emit(
        "question.raised", id=qid, task=task.key, kind=question.kind.value, title=question.title, check=held.check,
        criteria=list(held.criteria[:MAX_SUBJECTS]), tests=tests, **wb.asker(), **digests,
    )  # fmt: skip
    wb.emit(
        "check.inconclusive", task=task.key, phase=held.phase, check=held.check, criteria=list(held.criteria),
        tests=list(held.tests[:20]), reason=redact(held.reason), runs=list(held.runs), kept=list(held.kept[:50]),
        question=qid,
    )  # fmt: skip
    wb.commit(
        f"docs({wb.ref.name}): questions [skip ci]", task=task.key, attempt=step, phase="blocked", tdd=None,
        paths=[f"{wb.unit_rel}/{QUESTIONS_FILENAME}", *saved], exact_bytes=True,
    )  # fmt: skip
    wb.push()
    return [qid]


def _frozen_tests(red: RedOutcome) -> list[str]:
    return [p for p, f in red.manifest.files.items() if f.kind == "test"] if red.manifest else []


def _is_ignore(path: str) -> bool:
    return any(glob_match(glob, path) for glob in IGNORE_FILE_GLOBS)


def _frozen_paths(red: RedOutcome) -> list[str]:
    """The test and support files a person's answer can unfreeze: every manifest file but an ignore file, and the
    pre-existing tracked test files, which an answer that names one opens too."""
    if not red.manifest:
        return []
    return [*(p for p in red.manifest.files if not _is_ignore(p)), *red.manifest.preexisting]


def _frozen_ignore(red: RedOutcome) -> list[str]:
    return [p for p in red.manifest.files if _is_ignore(p)] if red.manifest else []


def _hung_frozen(wb: Workbench, red: RedOutcome, done: GreenOutcome) -> list[str]:
    """The tests of this green attempt that hit the per-test limit and are red tests of the task whose file is frozen:
    the red step's own files and the test files that an earlier red step of the task wrote (the manifest's
    `preexisting`, frozen by the test path freeze). A test that is not frozen is the implementation's to fix, with the
    test named in the next prompt."""
    frozen = {*_frozen_tests(red), *(red.manifest.preexisting if red.manifest else ())}
    return [h.id for h in done.hung if h.id in red.required and _test_file(wb, h.id) in frozen]


def _hang_question(wb: Workbench, tests: Sequence[str], done: GreenOutcome) -> ResultQuestion:
    """ONE technical question for the owner: which file, which test, which frame (W-D1). The first option is the
    suggested edit, so an `accepted` suggestion unfreezes the file (`_suggest_edits`, M1.12 F2)."""
    first = tests[0]
    path = _test_file(wb, first) or first.split("::", 1)[0]
    frame = next((h.frame for h in done.hung if h.id == first and h.frame), "")
    shown = ", ".join(tests[:MAX_HUNG_SHOWN])
    context = (
        f"The frozen test {shown} did not finish in {wb.cfg.gates.test_timeout_seconds()}s once the code works: it "
        "waits for something that the code under test does not provide (a peer that is never closed, a read with no "
        "data). It is frozen, so the implementer cannot change it. If the code is what keeps it waiting, say so in "
        "your answer."
    )
    if frame:
        context += f"\n\nIt was waiting here:\n```\n{frame[-HANG_FRAME_CHARS:]}\n```"
    return ResultQuestion(
        title=f"Frozen test {first} hangs once the code works",
        context=context,
        kind="technical",
        options=[
            f"Edit `{path}`: make the test finish (close the other end of what it waits on, or bound the read)",
            f"Keep `{path}` as it is and change the design so that the test can finish",
        ],
    )


def _ledger_text(wb: Workbench, excerpt: str) -> str:
    """The bounded form of a failure excerpt for the committed ledger: redacted whole, then cut (L4-IMP-064)."""
    redact = wb.redactor.redact_text
    return redact(ledger_excerpt(redact(excerpt)))


def _question_notes(wb: Workbench, failure: str | None, excerpt: str, chore: Sequence[str] | None = None) -> list[str]:
    """The harness notes of a question, in the order they are read (L4-IMP-102): the failure block of the tests a fix
    chore's findings name (`chore`: its findings, None for any other step), then why the previous attempt of the task
    and phase was rejected (its reason, 300 characters at most, and its ledger excerpt). The note of the case, which
    the question ends with, comes after them (`_with_note`)."""
    notes: list[str] = []
    if chore is not None and (block := fix_failure_text(wb, chore)):
        notes.append(
            f"Harness note: the verifier recorded these failures for the tests of this task's findings:\n{block}"
        )
    if failure:
        redact = (
            wb.redactor.redact_text
        )  # before the cut and after it: a token that straddles 300 must not be left in part
        note = f"Harness note: the previous attempt of this task was rejected: {redact(redact(failure)[:300])}"
        if shown := _ledger_text(wb, excerpt) if excerpt else "":
            note += f"\n{shown}"
        notes.append(note)
    return notes


def _retry_reason(failure: str | None, wb: Workbench, excerpt: str = "") -> str | None:
    """What the next attempt's prompt says about this one: the headline, the failure excerpt of the named tests (live
    wave A job 5699: a retry that held only an id repeated the same mistake three times), and whatever the guards put
    back or did not apply in the step (handbook 10: errors are observations; live M1.6 job 5537, where the agent never
    learned that the guard had changed its file and sent the same one three times)."""
    if not failure:
        return failure
    note = guard_note_text(wb.guard_notes)
    return "\n\n".join(part for part in (failure, excerpt, note) if part)


@dataclass(frozen=True)
class EscalationRequest:
    """What `run_task` asks its hook when a profile has failed `implementer.escalate_after` attempts of a phase."""

    task: str
    phase: Literal["red", "green", "single"]
    profile: str  # the profile that failed
    failures: tuple[tuple[str, str], ...]  # (profile, reason) of every failed attempt of this phase, oldest first
    attempt: int  # the attempt number of the next step
    spent: tuple[tuple[str, int], ...] = ()  # (profile, failed attempts) of each profile at `max_task_attempts` (D1)
    used: tuple[tuple[str, int], ...] = ()  # the same for each profile at `escalate_after` or more, spent ones too


def _failed_text(request: EscalationRequest, n: int, key: str, limit: int) -> str:
    return f"{n} failed attempts of {request.phase} of task {request.task} (implementer.{key} {limit})"


def spent_constraint(request: EscalationRequest, limit: int) -> Constraint:
    """The veto of a move's selection (L4-IMP-094 D1): a profile that has failed `limit` attempts of the phase in the
    task's window has no attempt left, so the walk goes on past it. Any other profile passes."""
    spent = dict(request.spent)

    def check(name: str, profile: Profile) -> str | None:
        if (n := spent.get(name, 0)) < limit:
            return None
        return "spent: " + _failed_text(request, n, "max_task_attempts", limit)

    return check


def used_constraint(request: EscalationRequest, limit_after: int, limit: int) -> Constraint:
    """The first pass of a move's selection (L4-IMP-094 D1): a profile that has failed `limit_after` attempts of the
    phase, its `escalate_after` share, is passed over while a later profile can take the step; a spent one gets the
    text of `spent_constraint`. The second pass (`spent_constraint` alone) runs when the first takes no profile."""
    used, spent = dict(request.used), spent_constraint(request, limit)

    def check(name: str, profile: Profile) -> str | None:
        if (why := spent(name, profile)) is not None:
            return why
        if (n := used.get(name, 0)) < limit_after:
            return None
        return "used its share: " + _failed_text(request, n, "escalate_after", limit_after)

    return check


Escalate = Callable[[Workbench, EscalationRequest], Workbench | str]  # a new workbench, or why there is none


def stall_spent_veto(wb: Workbench, task: Task, phase: str) -> Constraint:
    """L4-IMP-115: the veto that a stall limit's fallback adds to its own. A fallback selects again from the chain's
    start, and a profile whose failed attempts of `phase` in the task's window are at least
    `implementer.max_task_attempts` would end the task at once while an earlier profile has attempts left."""
    limit = wb.cfg.implementer.max_task_attempts
    failures = seed_attempts(wb, task).failures.get(phase, {})
    spent = tuple((name, n) for name, n in failures.items() if n >= limit)
    request = EscalationRequest(task.key, phase, wb.selected.profile_name, (), 0, spent=spent)  # type: ignore[arg-type]
    return spent_constraint(request, limit)


def stall_plan_for(
    wb: Workbench,
    factory: Factory,
    *,
    task_veto: Callable[[str], Constraint | None] = lambda key: None,
    movable: Callable[[str], bool] = lambda key: True,
) -> Callable[[Task, str], StallPlan]:
    """The `Workbench.stall_plan` of an owner that has a factory (L4-IMP-115, L4-AVL-015): the spent veto of the task's
    phase, the constraint that keeps a stall of kind `idle` or `time` moving forward only, and whether a profile after
    the stalled one with another cool-down key could take the step, which the move would ask with the task's own veto
    as well. `movable` says whether the task may move at all (the fix loop moves a task once). Everything is read when
    asked and nothing is recorded."""

    def plan(task: Task, phase: str) -> StallPlan:
        veto = stall_spent_veto(wb, task, phase)
        asked = tuple(c for c in (task_veto(task.key), veto) if c is not None)
        replaceable = movable(task.key) and factory.can_replace(wb.selected, asked)
        return StallPlan(replaceable, veto, factory.later_than(wb.selected))

    return plan


def _has_later(wb: Workbench, profile: str) -> bool:
    """Does `roles.implementer` list a profile after `profile`? (D1 condition 4)"""
    chain = wb.cfg.roles.implementer
    return profile in chain and chain.index(profile) + 1 < len(chain)


@dataclass(frozen=True)
class Seeded:
    """What the unit's ledger already says about a task's attempts since its window began (D7b)."""

    failures: dict[str, dict[str, int]]  # phase -> profile -> failed attempts
    reasons: dict[str, list[tuple[str, str]]]  # phase -> (profile, reason), oldest first
    attempts: dict[str, int]  # "red" | "green" (a single-phase chore's too) -> the highest attempt number used
    escalated_from: dict[str, str] = field(default_factory=dict)  # phase -> `from` of the newest move in the window


def seed_attempts(wb: Workbench, task: Task) -> Seeded:
    """The failed attempts of `task` in its window (after its last commit, retry, resume or restart; of this workbench's
    fix unit, or of none), counted as if they had failed in this run, so `max_task_attempts` and `escalate_after` hold
    across runs (L4-IMP-075). The next attempt number continues after the highest attempt of the phase, a stop
    (`deadline.reached{when: during}`) included: a step key `<task>/<phase>/<attempt>` is used once."""
    fix_unit = wb.event_context.get("fix_unit")
    failures: dict[str, dict[str, int]] = {"red": {}, "green": {}, "single": {}}
    reasons: dict[str, list[tuple[str, str]]] = {"red": [], "green": [], "single": []}
    attempts = {"red": 0, "green": 0}
    escalated_from: dict[str, str] = {}
    for event in deadline.window(_ledger_events(wb), task.key, fix_unit=fix_unit):
        data = event.data
        if data.get("task") != task.key or data.get("fix_unit") != fix_unit:
            continue
        phase = data.get("phase")
        if event.type == "implementer.escalated":  # the newest move of the phase wins (L4-IMP-094 D3)
            if phase in failures and isinstance(origin := data.get("from"), str) and origin:
                escalated_from[phase] = origin
            continue
        if event.type == "task.attempts_renewed":  # L4-IMP-104: an answer gave the green phase a new window
            if phase == "green":
                failures["green"], reasons["green"] = {}, []
                escalated_from.pop("green", None)  # `attempts` stays: a step key is used once
            continue
        failed = event.type == "task.attempt_failed"
        stopped = event.type == "deadline.reached" and data.get("when") == "during"
        if phase not in failures or not (failed or stopped):
            continue
        if failed:
            profile = str(data.get("profile") or "")
            failures[phase][profile] = failures[phase].get(profile, 0) + 1
            reasons[phase].append((profile, str(data.get("reason") or "")))
        number = data.get("attempt")
        if isinstance(number, int) and not isinstance(number, bool):
            key = "red" if phase == "red" else "green"
            attempts[key] = max(attempts[key], number)
    return Seeded(failures, reasons, attempts, escalated_from)


MAX_RENEWALS = 2  # renewals that clear a failed attempt, per task, between two retries, resumes or restarts


def _credited(events: Sequence[Any], task: Task, fix_unit: object) -> set[str]:
    """The question ids that an earlier renewal or an earlier answer's `task.unfrozen` of this task (and fix unit)
    names, over the whole ledger (L4-IMP-104). `question` of a person's `task.unfrozen` is a `", "`-joined list; an old
    event without a `reason` is a person's. The task's own text (`named_by_task`) credits nothing."""
    found: set[str] = set()
    for event in events:
        data = event.data
        if data.get("task") != task.key or data.get("fix_unit") != fix_unit:
            continue
        if event.type == "task.attempts_renewed" and isinstance(data.get("questions"), list):
            found.update(str(q) for q in data["questions"])
        elif event.type == "task.unfrozen" and data.get("reason") in (None, "human_answer", "delegate_answer"):
            found.update(q for q in str(data.get("question") or "").split(", ") if q)
    return found


def _renewals_since_reset(events: Sequence[Any], task: Task, fix_unit: object) -> int:
    """Renewals that cleared a failed attempt (`failed` above 0) after the newest `unit.retried`, `unit.resumed` or
    `unit.restarted`."""
    start = 0
    for index, event in enumerate(events):
        if event.type in deadline.RESETS:
            start = index + 1
    return sum(
        1
        for event in events[start:]
        if event.type == "task.attempts_renewed" and event.data.get("task") == task.key
        and event.data.get("fix_unit") == fix_unit and isinstance(event.data.get("failed"), int)
        and event.data["failed"] > 0
    )  # fmt: skip


def _renew_on_answers(
    wb: Workbench, task: Task, red: RedOutcome, seeded: Seeded, failures: dict[str, dict[str, int]],
    reasons: dict[str, list[tuple[str, str]]],
) -> None:  # fmt: skip
    """L4-IMP-104: before the task's next green attempt, an answer that opens a frozen file for this green and is
    credited nowhere yet gives the green phase a new window: `task.attempts_renewed` is recorded, and the failed
    attempts, their reasons and the newest move of the phase are cleared. Attempt numbers go on. The grants are those
    `run_green` uses (`unfreeze_for`): a person's, an agent's or the delegate's answer with a path; the task's own text
    renews nothing. A renewal that clears a failure is refused once `MAX_RENEWALS` were made since the last retry,
    resume or restart; one that clears none (`failed: 0`) is recorded all the same, so the answer cannot renew later."""
    assert red.manifest is not None
    grants = [
        g for g in unfreeze_for(wb, task, red.manifest).grants
        if g.reason in ("human_answer", "delegate_answer") and g.paths and g.question
    ]  # fmt: skip
    if not grants:
        return
    fix_unit = wb.event_context.get("fix_unit")
    events = _ledger_events(wb)
    credited = _credited(events, task, fix_unit)
    ids = sorted({g.question for g in grants if g.question and g.question not in credited})
    if not ids:
        return
    failed = sum(failures["green"].values())
    if failed > 0 and _renewals_since_reset(events, task, fix_unit) >= MAX_RENEWALS:
        log.warning(
            "task %s: no attempt renewal for %s: %d renewals since the last retry, resume or restart",
            task.key, ", ".join(ids), MAX_RENEWALS,
        )  # fmt: skip
        return
    wb.emit("task.attempts_renewed", task=task.key, phase="green", questions=ids, failed=failed)
    failures["green"].clear()
    reasons["green"].clear()
    seeded.escalated_from.pop("green", None)


def _escalate_if_due(
    wb: Workbench, task: Task, phase: str, failures: dict[str, dict[str, int]],
    reasons: dict[str, list[tuple[str, str]]], attempts: dict[str, int], escalate: Escalate | None, limit: int,
    limit_after: int, origin: str | None = None,
) -> tuple[Workbench, str | None]:  # fmt: skip
    """The escalation hook (D1 of escalate-and-note): when the selected profile has failed `escalate_after` attempts of
    `phase` and fewer than `max_task_attempts`, and a later profile exists, ask for the next profile's workbench. Run
    after a failed attempt, and before a task's first attempt when earlier runs' failures say so (L4-IMP-075). Returns
    the workbench the task goes on with, and why the hook refused a move (None: no move was asked, or it was made).
    `origin` asks the move from that profile in place of the selected one, the profile an earlier run moved the phase
    from (L4-IMP-094 D3); a refusal then records `on`, the profile the phase starts on. The profiles at
    `max_task_attempts` and at `escalate_after` go in the request, so the selection passes over them (D1)."""
    selected = wb.selected.profile_name
    profile = origin or selected
    if not escalate or not 1 <= limit_after < limit:
        return wb, None
    count = failures[phase].get(profile, 0)
    if not (limit_after <= count < limit and _has_later(wb, profile)):
        return wb, None
    number = attempts["red" if phase == "red" else "green"] + 1  # a single step counts with the green ones
    spent = tuple((p, n) for p, n in failures[phase].items() if n >= limit)
    used = tuple((p, n) for p, n in failures[phase].items() if n >= limit_after)
    request = EscalationRequest(task.key, phase, profile, tuple(reasons[phase]), number, spent, used)
    answer = escalate(wb, request)
    if isinstance(answer, str):
        wb.emit(
            "implementer.escalation_skipped", task=task.key, phase=phase, **{"from": profile},
            failures=count, reason=answer, **({"on": selected} if profile != selected else {}),
        )  # fmt: skip
        return wb, answer
    wb.emit(
        "implementer.escalated", task=task.key, phase=phase, **{"from": profile},
        to=answer.selected.profile_name, failures=count, attempt=request.attempt,
    )  # fmt: skip
    return answer, None


def _escalate_while_due(
    wb: Workbench, task: Task, phase: str, failures: dict[str, dict[str, int]],
    reasons: dict[str, list[tuple[str, str]]], attempts: dict[str, int], escalate: Escalate | None, limit: int,
    limit_after: int, origin: str | None = None,
) -> tuple[Workbench, str | None]:  # fmt: skip
    """Move the phase while a move is due (L4-IMP-094 D2): a move that lands on a profile which has itself failed
    `escalate_after` attempts of `phase` is asked again at once. Every move goes to a later profile, and the loop is
    bounded by the chain besides. `origin` is the profile the first move is asked from (D3); when it is refused the
    phase stays on the selected profile, and that profile's own count says whether to ask again. Returns the workbench
    and the newest refusal on the profile it ends on (None after a move)."""
    refusal: str | None = None
    for _ in range(len(wb.cfg.roles.implementer) + 1):  # one more than the chain: a refused `origin` does not stop it
        moved, why = _escalate_if_due(
            wb, task, phase, failures, reasons, attempts, escalate, limit, limit_after, origin
        )  # fmt: skip
        continuing, origin = origin is not None, None
        if moved.selected.profile_name != wb.selected.profile_name:
            wb, refusal = moved, None
            continue
        refusal = why or refusal
        if not continuing:
            break
    return wb, refusal


def _check_step(
    wb: Workbench, phase: str, task: str, attempt: int, *, red: tuple[str, Collection[str]] | None = None
) -> None:
    """The run deadline's check before a step (L4-IMP-067): a no-op without a deadline. Raises `DeadlineReached`. A
    step stopped at the last deadline starts only as the first step of a run (`stopped_last`, D7). `red`: for a green
    step, the red commit and the ids of the unit gate's report before it; the higher cap of a green step that runs the
    build and the e2e gate (L4-IMP-101) applies only when the task has browser tests that will run."""
    e2e = bool(phase == "green" and red is not None and deadline.current() is not None and task_runs_e2e(wb, *red))
    deadline.check(
        phase, task, attempt, None, read_events=lambda: _ledger_events(wb),
        gates_timeout_s=duration_seconds(wb.cfg.gates.timeout), fix_unit=wb.event_context.get("fix_unit"),
        e2e=e2e,
    )  # fmt: skip


def _resumes_at_green(wb: Workbench, task: Task) -> bool:
    """The branch holds this task's red checkpoint: the task starts with its green step (its setup and baseline belong
    to that step)."""
    last = _last_checkpoint(wb)
    return last is not None and last[1:] == (task.key, "red")


def run_task(
    wb: Workbench, task: Task, *, escalate: Escalate | None = None, carry: NearPass | None = None
) -> TaskOutcome:
    """One task. With a run deadline armed, a step that does not fit raises `DeadlineReached` before it starts, and a
    step that ran is timed (`step.timed`); the exception passes through, with the step's mark kept (L4-IMP-067).
    `carry`: the near pass (L4-IMP-100) that a `RoleLimit` of this task handed on (`RoleLimit.carry`, set by
    `agent_step` when it had applied one), for the green attempt that follows the fallback."""
    try:
        outcome = _run_task(wb, task, escalate=escalate, carry=carry)
    except deadline.DeadlineReached as exc:
        exc.fix_unit = exc.fix_unit or wb.event_context.get("fix_unit")  # a fix unit's stop is counted in its window
        raise
    except BaseException:
        with contextlib.suppress(Exception):
            deadline.release_task(wb.emit, task.key)
        raise
    deadline.release_task(wb.emit, task.key)
    return outcome


def _nearest(wb: Workbench, task: Task, phase: str) -> tuple[int, str] | None:
    """L4-IMP-100: the (attempt, profile) of the newest near pass of `phase` of this task in this run, from the run's
    ledger: a limit's fallback starts a new `_run_task`, so no local of one remembers the attempts of another."""
    fix_unit = wb.event_context.get("fix_unit")
    found: tuple[int, str] | None = None
    for event in _ledger_events(wb):
        data = event.data
        if (
            event.type == "task.attempt_failed" and event.run_id == wb.run_id and data.get("near_pass") is True
            and data.get("task") == task.key and data.get("phase") == phase and data.get("fix_unit") == fix_unit
            and isinstance(number := data.get("attempt"), int) and isinstance(data.get("profile"), str)
        ):  # fmt: skip
            found = (number, data["profile"])
    return found


def _run_task(
    wb: Workbench, task: Task, *, escalate: Escalate | None = None, carry: NearPass | None = None
) -> TaskOutcome:
    chore = chore_findings(wb.ref.path, task.title)  # a harness-tagged task of a fix unit: one phase, no test (D8)
    # failed attempts per phase and profile, in the order the profiles ran the phase (D3): each profile is held to
    # `escalate_after` when a later profile can take over, and to `max_task_attempts` otherwise. Those of earlier runs
    # count too (D7b); `attempts` is the `<task>/<phase>/<attempt>` of the step key, per phase
    failures, reasons, attempts = (seeded := seed_attempts(wb, task)).failures, seeded.reasons, seeded.attempts
    if deadline.current() is not None:  # the task's first step: before the red checkpoint is resumed (D3)
        first = "single" if chore else "green" if _resumes_at_green(wb, task) else "red"
        resumed = _last_checkpoint(wb) if first == "green" else None  # the red commit that this green step follows
        _check_step(
            wb, first, task.key, attempts["red" if first == "red" else "green"] + 1,
            red=(resumed[0], ()) if resumed is not None else None,
        )  # fmt: skip
    wb.emit("task.started", task=task.key, title=task.title)
    wb.served_model = None  # a model that served an earlier task's step did not ask this task's question
    limit = wb.cfg.implementer.max_task_attempts
    limit_after = wb.cfg.implementer.escalate_after
    failure: str | None = None
    excerpt = ""  # the failure text behind `failure`: in the next prompt, not in the ledger
    retry: str | None = (
        None  # `failure` and what the guards put back in that attempt: the next prompt's, not the ledger's
    )
    red: RedOutcome | None = None if chore else resume_red(wb, task)
    # L4-IMP-100: the changes of a green attempt that failed only its static gates, for the next attempt of this task
    # (a different `Workbench` after an escalation, so a local of this loop). One handed in by a limit's fallback is
    # against the red commit that is kept: with no red commit to resume, the red step runs again and it is dropped
    if red is None:
        carry = None
    start = "single" if chore else "red" if red is None else "green"
    if start == "green" and red is not None:  # L4-IMP-104: before `origin` is read and the escalation that precedes it
        _renew_on_answers(wb, task, red, seeded, failures, reasons)
    # D7b: earlier runs' failures can say to move through several profiles; the first move is asked from the profile
    # an earlier run moved the phase from, when that profile comes after this run's (L4-IMP-094 D3)
    chain = wb.cfg.roles.implementer
    origin = seeded.escalated_from.get(start)
    if origin is not None and not (
        origin in chain
        and wb.selected.profile_name in chain
        and chain.index(origin) > chain.index(wb.selected.profile_name)
    ):
        origin = None
    wb, why = _escalate_while_due(wb, task, start, failures, reasons, attempts, escalate, limit, limit_after, origin)
    refused: tuple[str, str] | None = (start, why) if why else None  # the newest refusal on the profile: (phase, why)
    while True:
        current = "single" if chore else ("red" if red is None else "green")
        if failures[current].get(wb.selected.profile_name, 0) >= limit:
            break
        wb.unsafe.clear()  # a refused write belongs to the attempt that met it
        wb.guard_notes.clear()  # only what the guards did in this attempt is told to the next one
        if chore:
            attempts["green"] += 1
            _check_step(wb, "single", task.key, attempts["green"])
            with deadline.timed(wb.emit):
                done = run_single(
                    wb, task, chore, attempt=attempts["green"], previous_failure=retry,
                    kind=chore_kind(wb.ref.path, task.title) or "fix", retake=chore_retakes(wb.ref.path, task.title),
                )  # fmt: skip
            if done.status == "ok":
                return TaskOutcome("done")
            if done.status == "blocked":
                ids = _raise_blocked(
                    wb, task, done.questions, done.summary, attempts["green"], chore_unit=wb.ref.id,
                    clauses=done.clauses, phase="single", chore_kind=chore_kind(wb.ref.path, task.title) or "fix",
                    notes=_question_notes(
                        wb, failure, excerpt, chore if (chore_kind(wb.ref.path, task.title) or "fix") == "fix" else None
                    ),
                )  # fmt: skip
                return TaskOutcome("blocked", "single", ids)
            if done.status == "held":  # the discrimination check of a test chore could not decide (L4-IMP-063)
                assert done.held is not None
                return TaskOutcome("blocked", "single", _raise_held(wb, task, done.held, attempts["green"]))
            phase, failure, excerpt = "single", done.reason, done.excerpt
        elif red is None:
            attempts["red"] += 1
            _check_step(wb, "red", task.key, attempts["red"])
            with deadline.timed(wb.emit):
                outcome = run_red(wb, task, attempt=attempts["red"], previous_failure=retry)
            if outcome.status == "blocked":
                ids = _raise_blocked(
                    wb, task, outcome.questions, outcome.summary, attempts["red"], clauses=outcome.clauses, phase="red",
                    notes=_question_notes(wb, failure, excerpt),
                )  # fmt: skip
                return TaskOutcome("blocked", "red", ids)
            if outcome.status == "held":  # a check L4 could not decide: no attempt counted, no escalation (D7)
                assert outcome.held is not None
                return TaskOutcome("blocked", "red", _raise_held(wb, task, outcome.held, attempts["red"]))
            if outcome.status == "already_satisfied":
                return TaskOutcome("done")  # the tests exist and pass: there is nothing for green to do
            if outcome.status == "ok":
                red, failure, retry, excerpt = outcome, None, None, ""
                _renew_on_answers(wb, task, red, seeded, failures, reasons)  # L4-IMP-104
                continue
            phase, failure, excerpt = "red", outcome.reason, outcome.excerpt
        else:
            attempts["green"] += 1
            assert red.manifest is not None and red.base_report is not None
            _check_step(
                wb, "green", task.key, attempts["green"],
                red=(red.manifest.red_sha, [*red.base_report.tests, *red.required]),
            )  # fmt: skip
            with deadline.timed(wb.emit):  # a `RoleLimit` carries the near pass its step applied (`agent_step`)
                done = run_green(wb, task, red, attempt=attempts["green"], previous_failure=retry, carry=carry)
            if done.status == "ok":
                return TaskOutcome("done")
            if done.status == "blocked":
                ids = _raise_blocked(
                    wb, task, done.questions, done.summary, attempts["green"], red, clauses=done.clauses, phase="green",
                    notes=_question_notes(wb, failure, excerpt),
                )  # fmt: skip
                return TaskOutcome("blocked", "green", ids)
            if done.status == "held":  # the test-at-red run could not decide: the red commit stays
                assert done.held is not None
                return TaskOutcome("blocked", "green", _raise_held(wb, task, done.held, attempts["green"]))
            phase, failure, excerpt = "green", done.reason, done.excerpt
            carry = done.near_pass  # applied once, or dropped: only the attempt just run can hand on a new one
            if hung_frozen := _hung_frozen(wb, red, done):
                # a frozen test that hangs once the code works is the owner's to edit: no attempt can change it, and
                # a halt would name nothing (W-D1). A test that is not frozen is retried with the frame in the prompt.
                question = _hang_question(wb, hung_frozen, done)
                ids = _raise_blocked(wb, task, [question], done.reason, attempts["green"], red)
                return TaskOutcome("blocked", "green", ids)
        retry = _retry_reason(failure, wb, excerpt)
        profile = wb.selected.profile_name
        failures[phase][profile] = failures[phase].get(profile, 0) + 1
        reasons[phase].append((profile, failure or ""))
        step = attempts["red" if phase == "red" else "green"]
        log.warning("%s: %s attempt %d failed on %s: %s", task.key, phase, step, profile, failure)
        wb.emit(
            "task.attempt_failed", task=task.key, phase=phase, attempt=step, profile=profile, reason=failure,
            excerpt_lines=len(excerpt.splitlines()),
            **({"excerpt": _ledger_text(wb, excerpt)} if excerpt else {}),
            **({"near_pass": True} if phase == "green" and carry is not None else {}),
        )  # fmt: skip
        before = wb.selected.profile_name
        wb, why = _escalate_while_due(wb, task, phase, failures, reasons, attempts, escalate, limit, limit_after)
        if why or wb.selected.profile_name != before:  # a move clears the refusal of the profile it left
            refused = (phase, why) if why else None
    if failure is None and reasons[current]:  # no attempt ran in this run: the newest failure of an earlier one
        failure = reasons[current][-1][1]
    ran = [{"profile": p, "failures": n} for p, n in failures[current].items()]
    where = current
    if len(ran) > 1:
        where += " on " + ", ".join(f"{p['profile']} ({p['failures']})" for p in ran)
    why_no_move = ""  # a move was refused while the phase was on this profile, and a later profile exists (D4)
    if refused is not None and refused[0] == current and _has_later(wb, wb.selected.profile_name):
        why_no_move = f"; no later profile can take it ({refused[1]})"
    near = _nearest(wb, task, current)  # D6: the newest near pass of this phase in this run
    # the orchestrator's `_halt` cuts the reason at 300 characters: the nearest attempt comes before the refused move,
    # whose reasons can be long, and the last failure
    nearest = (
        f"; nearest: attempt {near[0]} ({near[1]}) passed every test and failed only its lint or type gates"
        if near is not None else ""
    )  # fmt: skip
    reason = (
        f"task {task.key}: max_task_attempts ({limit}) reached in {where}{nearest}{why_no_move}; "
        f"last failure: {failure}"
    )
    if chore and chore_kind(wb.ref.path, task.title) == "repair":  # L4-IMP-091: the finding may be about the code
        reason += REPAIR_EXHAUSTED_NOTE
    wb.emit(
        "breaker.tripped", reason="max_task_attempts", task=task.key, phase=current,
        attempts=sum(failures[current].values()), profiles=ran, last_failure=failure,
        **({"near_pass": {"attempt": near[0], "profile": near[1]}} if near is not None else {}),
    )  # fmt: skip
    return TaskOutcome("halt", reason)
