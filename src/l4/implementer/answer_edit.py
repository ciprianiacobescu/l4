"""The grant of a red step: which of the task's own earlier tests a person's answer lets red correct in place
(L4-IMP-123).

A red step is a new step with the old test files in its base, so a red test that an earlier red step of the same task
wrote is, for this step, an existing test that L4-IMP-048 forbids changing. When a person has answered that such a test
is wrong, red may change it in place. `red_grant` reads the answers with the rule that green reads them with
(`unfreeze.eligible_answers` without the delegate: its accept never opens a file for red) and the own tests of the
files they name (`own_red.own_tests`, Python only: decision 5 of answer-red-edit). There is no freeze manifest at red,
so the files an answer can open are the files that hold an own test. Pure over a work bench: it records nothing."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from l4.gates.junit import TestReport
from l4.implementer.named_tests import test_id
from l4.implementer.own_red import Pair, own_tests, qualified
from l4.implementer.unfreeze import eligible_answers, narrow_named
from l4.specs.paths import names_path
from l4.specs.questions import QUESTIONS_FILENAME, QuestionsFile
from l4.state.ledger import LedgerEvent


@dataclass(frozen=True)
class RedGrant:
    """One answer's grant: `paths` the files it names that hold own tests, `tests` those tests (`(path, name)`) and
    `ids` the ids of the step's base report that name one of them. An answer that names a file and opens none has no
    `paths`: only `kept` says why."""

    question: str
    digest: str
    by: str  # `human`, or `agent` for an agent that acts for a person (L4-QMD-009)
    paths: tuple[str, ...]
    tests: tuple[Pair, ...]
    ids: tuple[str, ...] = ()
    kept: tuple[tuple[str, str], ...] = ()  # (path, why) of a file this answer names that stays closed


@dataclass(frozen=True)
class AnswerEdit:
    """What the answers grant red. `tests`: the granted `(path, name)` pairs, `name` as `tamper.facts_of` keys it;
    `ids`: the ids of the step's base report that name a granted test (a parametrised test gives several); `kept`:
    `(path, why)` for a file an answer names that stays closed. Empty when nothing is granted."""

    grants: tuple[RedGrant, ...] = ()

    @property
    def kept(self) -> tuple[tuple[str, str], ...]:
        return tuple(k for g in self.grants for k in g.kept)

    @property
    def tests(self) -> tuple[Pair, ...]:
        return tuple(sorted({pair for g in self.grants for pair in g.tests}))

    @property
    def ids(self) -> tuple[str, ...]:
        return tuple(sorted({i for g in self.grants for i in g.ids}))

    @property
    def opened(self) -> tuple[RedGrant, ...]:
        """The grants that open a file."""
        return tuple(g for g in self.grants if g.paths)

    @property
    def files(self) -> tuple[str, ...]:
        return tuple(sorted({p for g in self.opened for p in g.paths}))

    def listing(self) -> tuple[tuple[str, str], ...]:
        """`(path::Class::name, question)` for each granted test, the first answer that grants it."""
        seen: dict[str, str] = {}
        for g in self.opened:
            for path, name in g.tests:
                seen.setdefault(f"{path}::{name.replace('.', '::')}", g.question)
        return tuple(seen.items())

    @property
    def question(self) -> str | None:
        return ", ".join(g.question for g in self.opened) or None

    @property
    def digest(self) -> str | None:
        return self.opened[0].digest if self.opened else None

    @property
    def by(self) -> str | None:
        return self.opened[0].by if self.opened else None


def red_grant(
    wb: Any, task: Any, base_report: TestReport, *, events: Sequence[LedgerEvent] | None = None
) -> AnswerEdit:
    """The grant of `task`'s red step (L4-IMP-123). An answer grants when `eligible_answers` accepts it for the task's
    context (`wb.event_context`), its actor is `human` or `agent`, and it names (`names_path`) a file that holds at
    least one own test; at most `MAX_PATHS_PER_QUESTION` files per question. An `accepted` suggestion needs the question
    itself to name the file. `base_report`: the run at the step's base, which names the ids of the granted tests.
    `events`: the ledger events of the answers and of the window, read from the work bench when None."""
    file = QuestionsFile.load(wb.ref.path / QUESTIONS_FILENAME)
    if file is None:
        return AnswerEdit()
    from l4.implementer.tasks import task_scope
    from l4.implementer.tdd import _answer_events  # tdd imports this module

    events = _answer_events(wb) if events is None else events
    scope = task_scope(wb.provider.tasks(wb.ref), task.key)
    eligible = eligible_answers(file.questions, events, scope, fix_unit=wb.event_context.get("fix_unit") or None)
    if not eligible:  # no answer can grant: no git, no parse of a test file
        return AnswerEdit()
    own = own_tests(wb, task, events)
    if not own:
        return AnswerEdit()
    by_file: dict[str, list[Pair]] = {}
    for path, name in own:
        by_file.setdefault(path, []).append((path, name))
    grants: list[RedGrant] = []
    for entry in eligible:
        kept: list[tuple[str, str]] = []
        named = narrow_named(entry.question, [p for p in sorted(by_file) if names_path(entry.answer, p)], kept)
        tests = tuple(pair for path in named for pair in by_file[path])
        wanted = {test_id(path, name) for path, name in tests}
        ids = tuple(sorted(i for i in base_report.tests if qualified(i) in wanted))
        if named or kept:
            grants.append(RedGrant(entry.question.id, entry.digest, entry.by, tuple(named), tests, ids, tuple(kept)))
    return AnswerEdit(tuple(grants))
