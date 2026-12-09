"""What a human answer unfreezes for a task's green step, pure (M1.10 decision 6; L4-IMP-002, L4-QMD-005, L4-QMD-006).

Green may not edit a frozen test (the red commit's proof). When green finds the test itself wrong it asks, and a human
answers. An answer that *names* the test file lets exactly that file change in that task's next green, and only then.
Everything else stays frozen, and the verdict of the integrity check lists what was unfrozen and by which answer.
"""

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass

from l4.implementer.guards import IGNORE_FILE_GLOBS, FreezeManifest
from l4.implementer.tamper import facts_of
from l4.security.protected import ProtectedSet, glob_match
from l4.specs.paths import names_path
from l4.specs.questions import (
    Question,
    QuestionKind,
    QuestionStatus,
    answer_sha256,
    answered_by,
    effective_answer,
    unescape_text,
)
from l4.state.ledger import LedgerEvent

MAX_PATHS_PER_QUESTION = 3
_HUMAN_STATUSES = (QuestionStatus.ANSWERED, QuestionStatus.ACCEPTED)


@dataclass(frozen=True)
class Grant:
    """`question` and `answer_sha256` are None for a grant by the task's own text (`reason == "named_by_task"`, then
    `source` says whose text); an old ledger event without a `reason` is a `human_answer`. A `delegate_answer` grant
    carries the delegate's `profile` and `model` from the `question.answered` that recorded it."""

    question: str | None
    answer_sha256: str | None
    paths: tuple[str, ...]
    reason: str = "human_answer"
    source: str | None = None
    by: str = "human"  # `delegate` for reason `delegate_answer` (L4-DLG-014)
    profile: str | None = None
    model: str | None = None
    helper: bool = False  # `named_by_task`: a helper module red added, which green fills in (L4-IMP-083)


@dataclass(frozen=True)
class Unfreeze:
    """`grants`: one per question that unfreezes something; `kept`: `(path, why)` for a named file that stays frozen."""

    grants: tuple[Grant, ...] = ()
    kept: tuple[tuple[str, str], ...] = ()

    @property
    def paths(self) -> tuple[str, ...]:
        return tuple(sorted({p for g in self.grants for p in g.paths}))

    @property
    def question(self) -> str | None:
        return ", ".join(g.question for g in self.grants if g.question) or None

    @property
    def answer_sha256(self) -> str | None:
        return next((g.answer_sha256 for g in self.grants if g.answer_sha256), None)


def _is_ignore_file(path: str) -> bool:
    return any(glob_match(glob, path) for glob in IGNORE_FILE_GLOBS)


def _is_helper(path: str, manifest: FreezeManifest, red_text: Callable[[str], str | None] | None) -> bool:
    """A Python file red added, that is a regular file at the red commit and that defines no test (L4-IMP-083)."""
    frozen = manifest.files[path]
    if red_text is None or not (frozen.in_red and frozen.added and path.endswith(".py")) or frozen.sha256 is None:
        return False
    text = red_text(path)
    facts = facts_of(text) if text is not None else None
    return facts is not None and not any(f.test for f in facts.values())


def named_by_task(
    text: str, manifest: FreezeManifest, *, source: str, red_text: Callable[[str], str | None] | None = None
) -> Unfreeze:
    """The support files of `manifest` that the text block of a task names (D3 of unfreeze-and-answer): a Python file
    that is not an ignore file, was a regular file at the red commit and that red did not add or change. Paths come
    from the manifest, so a path outside it (another task's test file) is neither opened nor listed. At most
    `MAX_PATHS_PER_QUESTION` open, in sorted order; every other named manifest path is `kept` with its reason.
    `red_text` reads a file at the red commit: with it, a helper that red added and that defines no test is opened too
    (a grant with `helper=True`, L4-IMP-083); a red file with tests stays a red test."""
    opened: list[str] = []
    helpers: list[str] = []
    kept: list[tuple[str, str]] = []
    for path in sorted(manifest.files):
        if not names_path(text, path, dot_slash=True):
            continue
        frozen = manifest.files[path]
        helper = frozen.kind == "test" and _is_helper(path, manifest, red_text)
        if frozen.kind == "test" and not helper:
            kept.append((path, "a red test of this task"))
        elif _is_ignore_file(path):
            kept.append((path, "an ignore file"))
        elif frozen.in_red and not helper:
            kept.append((path, "the red step of this task changed it"))
        elif not path.endswith(".py"):
            kept.append((path, "not a Python file: a person decides"))
        elif frozen.sha256 is None:
            kept.append((path, "a symlink at the red commit"))
        elif len(opened) + len(helpers) >= MAX_PATHS_PER_QUESTION:
            kept.append((path, f"more than {MAX_PATHS_PER_QUESTION} paths named"))
        else:
            (helpers if helper else opened).append(path)
    grants = tuple(
        Grant(None, None, tuple(paths), reason="named_by_task", source=source, helper=flag)
        for paths, flag in ((opened, False), (helpers, True))
        if paths
    )
    return Unfreeze(grants, tuple(kept))


NOTE_PREFIX = "Harness note:"


def unfreeze_note(
    text: str,
    frozen: Sequence[str],
    *,
    suggested: bool,
    ignore: Sequence[str] = (),
    unit: str | None = None,
    qid_hint: bool = True,
) -> str:
    """What the harness adds to the question of a blocked green step so that a human knows how a frozen file is
    unfrozen (M1.13, W-C3; D7 of unfreeze-and-answer): the rule of `unfrozen`, in words. `frozen` are the frozen test
    and support files, `ignore` the ignore files of the manifest, which an answer never unfreezes. The note names only
    the files that `text` (the agent's own title, context and options) already names, at most
    `MAX_PATHS_PER_QUESTION`: the question text is what an `accepted` suggestion is held to (`names_path(asked,
    path)`), so a file the note named on its own would widen it. It never offers an edit that the harness refuses: an
    ignore file is never offered. `suggested`: the first option is an "Edit `<path>`: <change>" that is also the
    suggested answer, so `accepted` takes it. `unit` and `qid_hint` shape the `l4 questions accept` line."""
    named = [path for path in sorted(frozen) if names_path(text, path)][:MAX_PATHS_PER_QUESTION]
    ignored = [path for path in sorted(ignore) if names_path(text, path)][:MAX_PATHS_PER_QUESTION]
    ignore_rule = "An ignore file is never unfrozen by an answer, whatever it says."
    if ignored:
        listed = ", ".join(f"`{path}`" for path in ignored)
        ignore_rule = f"{listed} is an ignore file: it is never unfrozen by an answer, whatever it says."
    if not named:
        return (
            f"{NOTE_PREFIX} this task's red tests and test-support files are frozen, and green may change one only "
            "when the answer names its path. This question names no frozen test or support file, so an answer to it "
            f"cannot unfreeze anything. {ignore_rule}"
        )
    files = ", ".join(f"`{path}`" for path in named)
    accept = "`accepted` or `answered`"
    command = " or run `l4 questions accept Q-NNN --unit <unit>`" if qid_hint else ""
    if command and unit:
        command = command.replace("<unit>", unit)
    how = (
        f"set **Status** to {accept} to take option 1, which names the file, or write an answer that names its path"
        if suggested
        else "write an answer that names its path exactly as written here"
    )
    return (
        f"{NOTE_PREFIX} the red tests and test-support files of this task are frozen. To let the next green change "
        f"{files}, {how}{command}, then commit and push. {ignore_rule} An answer that does not name the file leaves "
        "it frozen, and an answer edited after a run has used it counts as an override and unfreezes nothing."
    )


def forbidden_note(found: Sequence[tuple[str, str]], *, unit: str | None = None) -> str:
    """What the harness adds to a technical question that follows the removal of a path under `odd.forbidden_paths`, or
    that names one (forbidden-path-intake D5; L4-IMP-015). `found`: (path, glob). An answer cannot let an agent write
    such a path, so the note names the two ways on instead of how a frozen test is unfrozen: a person's commit on the
    unit branch (a protected path that only people's commits changed is listed, not reverted: L4-SEC-004), or an
    explicit `odd.forbidden_paths` on the base branch without the glob."""
    paths = ", ".join(f"`{path}`" for path, _ in found)
    pairs = ", ".join(f"`{path}` (`{glob}`)" for path, glob in found)
    # a contract path (CI files) stays protected whatever `odd.forbidden_paths` says: only a person's commit helps
    globs = ", ".join(
        f"`{glob}`" for glob in dict.fromkeys(glob for path, glob in found if ProtectedSet().match(path) is None)
    )
    many = len(found) > 1
    answer = f'l4 questions answer Q-NNN --unit {unit or "<unit>"} --text "..."'
    subject = f"{pairs} are forbidden" if many else f"{paths} is forbidden by `odd.forbidden_paths` (`{found[0][1]}`)"
    if many:
        subject += " by `odd.forbidden_paths`"
    config = (
        f", or sets `odd.forbidden_paths` in `.l4/config.yaml` on the base branch to an explicit list without {globs}"
        if globs
        else ""
    )
    return (
        f"{NOTE_PREFIX} {subject}. No agent may write {'them' if many else 'it'} and no answer changes that. "
        f"A person commits {paths} on the unit branch (listed, not reverted: L4-SEC-004){config}; then "
        f"answer with `{answer}`."
    )


# An agent that answers through `l4 questions` acts for the person who allowed it (`clarifier.answer_by_agents`), so its
# answer opens what a person's does (L4-QMD-009; as on 0.4.18, before the actor was recorded). The delegate's does not.
PERSON_OR_AGENT = ("human", "agent")


def recorded_digests(events: Sequence[LedgerEvent], actors: Collection[str] = ("human",)) -> dict[str, set[str]]:
    """Per question id, the `answer_sha256` of every `question.answered{by: <one of actors>}` the ledger holds."""
    found: dict[str, set[str]] = {}
    for event in events:
        if event.type == "question.answered" and event.data.get("by") in actors:
            found.setdefault(str(event.data.get("id")), set()).add(str(event.data.get("answer_sha256")))
    return found


def by_whom(events: Sequence[LedgerEvent], question: str, digest: str) -> str:
    """`human` when a person recorded this answer, else `agent` (an agent acts for the person who allowed it,
    L4-QMD-009, but a grant never passes for a person's: review 2, N2)."""
    people = recorded_digests(events, ("human",))
    return "human" if digest in people.get(question, set()) else "agent"


def delegate_records(events: Sequence[LedgerEvent]) -> dict[tuple[str, str], tuple[str | None, str | None]]:
    """`(question id, answer_sha256)` -> `(profile, model)` of every `question.answered{by: delegate}`."""
    found: dict[tuple[str, str], tuple[str | None, str | None]] = {}
    for event in events:
        if event.type == "question.answered" and event.data.get("by") == "delegate":
            profile, model = event.data.get("profile"), event.data.get("model")
            found[(str(event.data.get("id")), str(event.data.get("answer_sha256")))] = (
                profile if isinstance(profile, str) else None,
                model if isinstance(model, str) else None,
            )
    return found


class AnyContext:
    """`fix_unit` left out: a record counts whatever fix unit it carries (a caller that is not context-aware)."""


ANY_CONTEXT = AnyContext()


def in_context(events: Sequence[LedgerEvent], fix_unit: "str | None | AnyContext") -> Sequence[LedgerEvent]:
    """The events of one context: the unit's own (`fix_unit` None, events without a `fix_unit`) or a fix unit's. The
    events of a fix unit's questions are in its parent's ledger under `fix_unit`, so a record is matched by the
    question's full key, not the id alone (SCN-IMP-677)."""
    if isinstance(fix_unit, AnyContext):
        return events
    return [e for e in events if (e.data.get("fix_unit") or None) == fix_unit]


@dataclass(frozen=True)
class Eligible:
    """A question that passed the checks before a file is looked at (`eligible_answers`). `by`: `human` or `agent` for
    a record of a person or of an agent that acts for one; `delegate` for the delegate's accepted suggestion alone
    (`profile` and `model` are its record's)."""

    question: Question
    digest: str
    answer: str
    by: str
    profile: str | None = None
    model: str | None = None


def eligible_answers(
    questions: Sequence[Question],
    events: Sequence[LedgerEvent],
    scope: Collection[str],
    *,
    delegate_unfreeze: bool = False,
    fix_unit: "str | None | AnyContext" = ANY_CONTEXT,
) -> list[Eligible]:
    """The questions whose answer may open a frozen file, before any file is looked at: the rule of `unfrozen`
    (L4-IMP-015) that green and red (L4-IMP-123) share. The Status is `answered` or `accepted` by a human, the kind is
    not `verdict` or `harness`, the question blocks the task or an ancestor (`scope`), and the ledger recorded the text
    as it is now: `question.answered{by: human | agent}` with its digest, or, with `delegate_unfreeze`, the delegate's
    accept of a suggestion. A record counts when its `fix_unit` is `fix_unit` (None: the unit's own); left out, any
    record does."""
    events = in_context(events, fix_unit)
    digests = recorded_digests(events, PERSON_OR_AGENT)
    by_delegate = delegate_records(events) if delegate_unfreeze else {}
    found: list[Eligible] = []
    for question in questions:
        if question.status not in _HUMAN_STATUSES or answered_by(question) != "human":
            continue
        if question.kind in (QuestionKind.VERDICT, QuestionKind.HARNESS) or not (
            set(question.blocking_tasks) & set(scope)
        ):
            continue
        digest = answer_sha256(question)
        answer = effective_answer(question)
        if digest is None or answer is None:
            continue
        who = by_delegate.get((question.id, digest)) if question.status is QuestionStatus.ACCEPTED else None
        if digest in digests.get(question.id, set()):
            found.append(Eligible(question, digest, answer, by_whom(events, question.id, digest)))
        elif who is not None:  # the delegate's accept alone (D15)
            found.append(Eligible(question, digest, answer, "delegate", *who))
    return found


def narrow_named(question: Question, paths: list[str], kept: list[tuple[str, str]]) -> list[str]:
    """`paths` that an answer to `question` may open, in order: an `accepted` suggestion is the clarifier's text, so it
    may not widen what was asked (the question itself names the path too), and at most `MAX_PATHS_PER_QUESTION` open.
    What drops out is added to `kept` with its reason."""
    paths = list(paths)
    if question.status is QuestionStatus.ACCEPTED:
        asked = "\n".join((question.title, unescape_text(question.context_text), unescape_text(question.options_text)))
        for path in [p for p in paths if not names_path(asked, p)]:
            paths.remove(path)
            kept.append((path, f"an accepted suggestion names it, the question {question.id} does not"))
    kept.extend(
        (p, f"more than {MAX_PATHS_PER_QUESTION} paths named by {question.id}") for p in paths[MAX_PATHS_PER_QUESTION:]
    )
    return paths[:MAX_PATHS_PER_QUESTION]


def unfrozen(
    questions: Sequence[Question],
    events: Sequence[LedgerEvent],
    scope: Collection[str],
    manifest: FreezeManifest,
    *,
    delegate_unfreeze: bool = False,
    fix_task: bool = False,
    fix_unit: "str | None | AnyContext" = ANY_CONTEXT,
) -> Unfreeze:
    """The test files of `manifest` that the answers of `questions` unfreeze for a task whose own key and ancestors are
    `scope`. A question counts when `eligible_answers` says so (Status `answered` or `accepted` by a human, the ledger
    recorded an answer with the digest of the text as it is now, its kind is not `verdict` and it blocks the task). The
    text must name the file; a test or a support file it names opens, so does a pre-existing tracked test file of the
    manifest (one red did not touch, which the task may have to change), an ignore file stays frozen (`kept`). An
    `accepted` answer is the clarifier's suggestion, so the question itself (title, Context, Options) must name the file
    too; a human's own answer may name any test or support file. `fix_unit`: the context of the task (None: the unit's
    own); a record of another context does not count (SCN-IMP-677).

    `delegate_unfreeze` (`delegate.unfreeze` of the base branch, L4-DLG-014): an `accepted` suggestion that the ledger
    says the delegate accepted (`question.answered{by: delegate}` with the digest of the text as it is now) counts like
    a person's, with the rules of an accepted suggestion and the reason `delegate_answer`. A delegate's own text never
    unfreezes anything. A grant the delegate's accept alone makes opens test files only (a `support` file of the
    manifest stays frozen, `kept`) and nothing in a fix task (`fix_task`, L4-DLG-014, L4-DLG-025): the reply-time
    check is not the only one."""
    grants: list[Grant] = []
    kept: list[tuple[str, str]] = []
    for entry in eligible_answers(questions, events, scope, delegate_unfreeze=delegate_unfreeze, fix_unit=fix_unit):
        question, delegated = entry.question, entry.by == "delegate"
        named = [path for path in sorted(manifest.files) if names_path(entry.answer, path)]
        tests = [p for p in named if not _is_ignore_file(p)]  # a test or a support file: the person decides
        # a tracked test file that red did not touch (never a red test: those are in `manifest.files`)
        tests += [p for p in manifest.preexisting if p not in manifest.files and names_path(entry.answer, p)]
        kept.extend((p, "an ignore file") for p in named if _is_ignore_file(p))
        if delegated:  # the delegate's accept alone (D15)
            for path in [
                p for p in tests if (frozen := manifest.files.get(p)) is not None and frozen.kind == "support"
            ]:
                tests.remove(path)
                kept.append((path, "a test-support file: a delegate's answer opens test files only"))
            if fix_task:
                kept.extend((p, "a fix task: a delegate's answer opens nothing in it") for p in tests)
                tests = []
        opened = narrow_named(question, tests, kept)
        if opened and not delegated:
            grants.append(Grant(question.id, entry.digest, tuple(opened), by=entry.by))
        elif opened:
            grants.append(
                Grant(
                    question.id,
                    entry.digest,
                    tuple(opened),
                    reason="delegate_answer",
                    by="delegate",
                    profile=entry.profile,
                    model=entry.model,
                )  # fmt: skip
            )
    return Unfreeze(tuple(grants), tuple(kept))


RUNNER_FROZEN = "the runner sections are frozen from red to green (L4-IMP-002)"


def config_opened(
    questions: Sequence[Question],
    events: Sequence[LedgerEvent],
    scope: Collection[str],
    candidates: Mapping[str, Collection[str]],
    *,
    phase: str,
) -> Unfreeze:
    """The gate and runner configuration files that a person's answer opens for a task's step (L4-IMP-041), with the
    rules of `unfrozen` (L4-IMP-015): the Status is `answered` or `accepted` by a human, never
    `answered-by-clarifier`; the ledger recorded it with the digest of the text as it is now; the question is not a
    verdict question and blocks the task or an ancestor (`scope`); the answer names the path; an `accepted` suggestion
    only a path the question names too; at most `MAX_PATHS_PER_QUESTION` open per question.

    `candidates`: path -> the kinds (`gate`, `runner`) of every configuration file at the step base. In green a file
    that holds only runner configuration is `kept` with the reason (the red-to-green freeze is never lifted); a manifest
    opens for its gate sections only (the caller allows `gate` for an opened path in green)."""
    digests = recorded_digests(events, PERSON_OR_AGENT)
    grants: list[Grant] = []
    kept: list[tuple[str, str]] = []
    for question in questions:
        if question.status not in _HUMAN_STATUSES or answered_by(question) != "human":
            continue
        if question.kind in (QuestionKind.VERDICT, QuestionKind.HARNESS) or not (
            set(question.blocking_tasks) & set(scope)
        ):
            continue
        digest = answer_sha256(question)
        answer = effective_answer(question)
        if digest is None or answer is None or digest not in digests.get(question.id, set()):
            continue
        opened = [path for path in sorted(candidates) if names_path(answer, path, dot_slash=True)]
        if question.status is QuestionStatus.ACCEPTED:  # the clarifier's text: it may not widen what was asked
            asked = "\n".join(
                (question.title, unescape_text(question.context_text), unescape_text(question.options_text))
            )
            for path in [p for p in opened if not names_path(asked, p, dot_slash=True)]:
                opened.remove(path)
                kept.append((path, f"an accepted suggestion names it, the question {question.id} does not"))
        if phase == "green":
            for path in [p for p in opened if set(candidates[p]) == {"runner"}]:
                opened.remove(path)
                kept.append((path, RUNNER_FROZEN))
        for path in opened[MAX_PATHS_PER_QUESTION:]:
            kept.append((path, f"more than {MAX_PATHS_PER_QUESTION} paths named by {question.id}"))
        if opened:
            grants.append(
                Grant(
                    question.id, digest, tuple(opened[:MAX_PATHS_PER_QUESTION]), by=by_whom(events, question.id, digest)
                )
            )
    return Unfreeze(tuple(grants), tuple(kept))
