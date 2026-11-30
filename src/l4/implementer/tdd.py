"""One red or green agent step and its checks (SPEC L4-IMP-002, L4-IMP-006, L4-IMP-007).

Every step: `gates.setup` (G2), the agent in the agent sandbox, the protected-path revert, the checks, and only then a
checkpoint commit. Red is valid iff every new test fails and nothing that passed at the base fails. Green is valid iff
every red test passes and nothing that passed at the base fails. Both phases also run `gates.lint` and
`gates.typecheck`: a gate that passed at the step base must still pass (red, so a lint error is never frozen into a
test file; green), one that already failed at the base is a `gate.static_baseline_failed` warning.
Red also rebuilds production files (`stubs`), checks failure kinds and criteria, and proves each criterion
discriminating (`discrimination`). M1: implementer-tdd-loop 1.9 (repair prompt), 1.25 (TDD exemptions), the scratch
checkout of the red commit for green (a).
"""

import hashlib
import logging
import math
import os
import re
import shlex
import shutil
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from l4 import deadline
from l4.accepted import read_accepted
from l4.agents.activity import ActivityWatch, Beat, ago, beat_text
from l4.agents.base import STALL_KINDS, LimitSignal, PermissionPolicy, RunRequest, RunResult, denial_facts
from l4.ci.failing_step import (
    STEP_GATE_PREFIX,
    ChoreCiStep,
    chore_ci_job,
    chore_ci_steps,
    last_ci_steps,
    reproduction,
)
from l4.ci.gitlab_jobs import GITLAB_CI_RELPATH
from l4.clarifier.actor import answer_actor
from l4.clarifier.inject import RenderedAnswers, render_answer_blocks
from l4.config.schema import duration_seconds
from l4.evidence.diffcov import CODE_SUFFIXES
from l4.evidence.scope import file_kind
from l4.exitcodes import ExitCode, L4Exit
from l4.fsutil import (
    LinkedPath,
    UnsafeFile,
    linked_component,
    read_inside,
    reject_symlinks,
    unlink_inside,
    write_inside,
)
from l4.gates.coverage import cov_env, is_python_gate, project_python
from l4.gates.e2e import E2E_TEST_DIR, ServerNotReady, e2e_configured, e2e_test_dir, run_e2e
from l4.gates.hang import TIMEOUT_MARKER, HungTest, hung_tests
from l4.gates.junit import TestCase, TestReport, fold_subtest_id
from l4.gates.runner import GateResult
from l4.gates.trace import trace_env
from l4.implementer import own_red, red_check, resultalias
from l4.implementer.answer_edit import AnswerEdit, red_grant
from l4.implementer.base_run import VIA as BASE_VIA
from l4.implementer.base_run import BaseRunResult, combine, confirmed_by_base_run
from l4.implementer.browser_tests import (
    collectable_tests,
    is_pytest_file,
    match_task_tests,
    module_files,
    selecting_option,
    shared_with_unit_gate,
)
from l4.implementer.clauses import (
    ClauseAsk,
    clause_question,
    foreign_problems,
    recorded_entries,
    split_clauses,
    unasserted_excerpt,
)
from l4.implementer.discrimination import (
    PROOF_PRE_SATISFIED,
    PROOF_RED_ASSERTION,
    PROOF_ZERO_VALUE,
    VIA_NOT_APPLICABLE,
    PreSatisfied,
    _is_test_path,
    _put,
    _test_file,
    confirm_pre_satisfied,
    discriminate_extra,
    fails_at_red,
    fails_on_zero,
    head_stub_modules,
    no_assertion_failure,
    red_code_in_place,
    unit_base,
    vacuity_check,
)
from l4.implementer.earlier_red import VIA, EarlierRed, confirmed_by_earlier_red
from l4.implementer.excerpt import _redact_keys, failure_excerpt, lint_excerpt
from l4.implementer.gateconfig import config_files, revert_gate_config
from l4.implementer.guards import (
    IGNORE_FILE_GLOBS,
    EncodingChange,
    FreezeManifest,
    appended_only,
    build_manifest,
    encoding_reason,
    manifest_at_head,
    restore_frozen,
    restore_test_paths,
    revert_python_encoding,
)
from l4.implementer.held import (
    MAX_LINE_CHARS,
    HeldCheck,
    Override,
    RepairedTest,
    accepted_overrides,
    held_question,
    recorded_repair_blobs,
    text_lines,
)
from l4.implementer.held_patch import (
    NearPass,
    Refused,
    accepted_tests_block,
    apply_near_pass,
    arm_replay_guard,
    capture,
    close_replay_guard,
    drop_near_pass,
    find_replay,
    release_replay,
    repair_blobs,
    replay_step,
    restore_replay,
    step_patch,
)
from l4.implementer.named_tests import NamedTests, language_of, named_tests, test_id
from l4.implementer.normalize import StepFacts, find_result, normalize
from l4.implementer.opened import check_filled_helper, check_opened, unit_modules
from l4.implementer.prompt import PromptContext, data_block, defuse, render_prompt, result_values_line
from l4.implementer.recheck import recheck_step, tree_before
from l4.implementer.red_check import Full, Targeted
from l4.implementer.reopen import is_reopened, pending_stale
from l4.implementer.repaircheck import check_repair_files
from l4.implementer.repaircheck import reason as repair_reason
from l4.implementer.result import (
    RESULT_SCHEMA,
    ImplementerResult,
    ResultInvalid,
    ResultQuestion,
    TraceRules,
    cap_universe,
    check_criteria,
    over_cap_text,
    parse_result,
    trace_rules,
)
from l4.implementer.resultalias import RESULT_ALIAS_PATH
from l4.implementer.retrynote import RetryNote, note_block, retry_note
from l4.implementer.stubs import (
    ProductionGuard,
    RedScope,
    enforce_red_scope,
    escaping_links,
    is_tool_noise,
    restore_to_base,
)
from l4.implementer.tamper import Tampered, compare, facts_of, moved, names_test_id
from l4.implementer.tasks import task_scope, tick_completed_parents
from l4.implementer.test_locate import outside_tests, test_names_of, window
from l4.implementer.unfreeze import Unfreeze, config_opened, named_by_task, unfrozen
from l4.implementer.unit_context import CHARS_PER_TOKEN, prompt_inputs
from l4.implementer.uvseed import ensure_uv_seed
from l4.implementer.workbench import PreviousAttempt, StallPlan, UnsafeWrite, Workbench
from l4.memory.inject import Injection, inject_for_task, task_paths
from l4.sandbox.env import build_agent_env, cache_env, gate_ci_env
from l4.security.protected import changed_paths, glob_match, revert_protected
from l4.specs.base import Criterion, Framework, Marker, Task, UnitRef
from l4.specs.criteria import linked_criteria, own_criteria, spec_baseline, trace_ids, unchanged_ids
from l4.specs.fixmark import read_fix_marker
from l4.specs.followup import read_follow_up_marker
from l4.specs.kiro import parse_kiro_tasks
from l4.specs.markers import MAX_TASKS_BYTES
from l4.specs.openspec import parse_openspec_tasks
from l4.specs.questions import QUESTIONS_FILENAME, QuestionsFile
from l4.specs.tasks_text import task_context
from l4.state.ledger import LedgerEvent, read_ledger
from l4.vcs.errors import GitError
from l4.vcs.secretscan import step_secret_reason, worktree_secrets
from l4.verifier.failures import e2e_ids_of, failure_block, finding_test_ids, shown_failure_ids
from l4.verifier.gates import judge_e2e, run_build_only
from l4.verifier.repairs import RepairTest, repair_candidates
from l4.verifier.scan import has_human_tag
from l4.verifier.types import finding_id
from l4.yolo.digest import RevisionMissing, unit_digest

log = logging.getLogger("l4.implementer")
beat_log = logging.getLogger("l4")  # the progress trace's logger: the heartbeat line looks like its lines
Phase = Literal["red", "green", "single"]
Status = Literal["ok", "failed", "blocked"]
LIMIT_STATUSES = ("quota", "rate_limited", "auth")
MAX_LISTED = 5
HANG_EXIT = 70  # the exit code `l4_trace` ends a run with after a hard hang
HANG_FRAME_CHARS = 1500
MAX_LOG_READ_CHARS = 200_000
CI_REASON_LINES = 15  # the end of a failing CI step's output that the retry prompt shows


class SetupFailed(L4Exit):
    """`gates.setup` failed: the environment is not ready (exit 3). The phase does not change, so a rerun resumes."""

    def __init__(self, message: str) -> None:
        super().__init__(ExitCode.DOCTOR_FAILED, message)


class BaselineFailed(Exception):
    """The test gate cannot run at the step base: no report, a timeout or a collection error. The unit is halted."""


class PlantedLink(Exception):
    """A gate run put a symbolic link on the path of a file the harness restores (L4-SEC-021). The harness removed it
    and wrote nothing through it, and discarded the attempt; the unit halts at once, like a secret in a push: code that
    plants a link in the worktree is not an attempt to retry but evidence for a person. `links` is the record."""

    def __init__(self, reason: str, links: Sequence[UnsafeWrite]) -> None:
        super().__init__(reason)
        self.links = tuple(links)


def stop_on_unsafe(wb: Workbench) -> str:
    """ "" when no harness write was refused in this attempt. A planted link discards the attempt and raises
    `PlantedLink`; any other refusal (`restore failed`) returns the reason that fails the attempt."""
    if links := wb.planted_links():
        reason = wb.unsafe_reason()
        wb.discard_changes()
        raise PlantedLink(reason, links)
    return wb.unsafe_reason()


MAX_LINKS_SHOWN = 5


def outside_links_reason(wb: Workbench, base: str, phase: str) -> str:
    """L4-SEC-020 part e: "" when the step leaves no symbolic link that points outside the worktree (an absolute target
    or one that climbs above the root) beyond what `base` already held. Else one `guard.violation` per link, and the
    reason that fails the attempt before its commit; the caller discards the changes."""
    found = escaping_links(wb, base)
    for path, target in found:
        wb.emit(
            "guard.violation", phase=phase, rule="link outside worktree", path=path, action="refused",
            target=target, why=f"it points to {target}, outside the worktree",
        )  # fmt: skip
    if not found:
        return ""
    shown = ", ".join(f"{path} -> {target}" for path, target in found[:MAX_LINKS_SHOWN])
    more = f" (+{len(found) - MAX_LINKS_SHOWN} more)" if len(found) > MAX_LINKS_SHOWN else ""
    return (
        f"the step left a symbolic link that points outside the worktree: {shown}{more}. A link that leaves the "
        "repository is never committed; nothing of this attempt is kept"
    )


class RoleLimit(Exception):
    """The agent reported a usage limit or lost its login mid-run: the role is unavailable (exit 12)."""

    def __init__(self, result: RunResult, carry: NearPass | None = None) -> None:
        super().__init__(result.detail or result.status)
        self.result = result
        # L4-IMP-100: the near pass the limited green step started from (applied, not only handed in), for the
        # fallback's next profile; None for every other limit (a red step's, a verifier's)
        self.carry = carry


Excerpter = Callable[[TestReport, Sequence[str]], str]  # (report, test ids) -> the bounded, redacted failure text


@dataclass(frozen=True)
class RedVerdict:
    ok: bool
    reason: str = ""
    excerpt: str = ""  # why the named tests failed (L4-IMP-008): for the next prompt only, not the ledger
    regressed: tuple[str, ...] = ()  # set only by `red broke existing tests`, the last reason: the ids (L4-IMP-105)


@dataclass
class StepOutcome:
    kind: Status | Literal["held"]
    result: ImplementerResult | None = None
    reason: str = ""
    excerpt: str = ""  # harness text for the next prompt (the allowed result values after `result invalid`)
    dropped_questions: int = 0  # malformed questions that the normalization dropped from a `blocked` result
    clauses: tuple[ClauseAsk, ...] = ()  # the questions of the new `unasserted` entries (L4-IMP-095), after its own
    held: HeldCheck | None = None  # kind "held": an accepted step that cannot be replayed (L4-IMP-065)

    @property
    def blocked_summary(self) -> str:
        """The summary that becomes the one question of a `blocked` step with none (L4-IMP-021)."""
        summary = self.result.summary if self.result else ""
        if not self.dropped_questions:
            return summary
        return f"{summary} ({self.dropped_questions} malformed questions were dropped)"


@dataclass
class RedOutcome:
    status: Status | Literal["already_satisfied", "held"]
    reason: str = ""
    sha: str | None = None
    new_ids: frozenset[str] = frozenset()
    manifest: FreezeManifest | None = None
    base_report: TestReport | None = None
    questions: Sequence[ResultQuestion] = field(default_factory=list)
    clauses: tuple[ClauseAsk, ...] = ()  # status "blocked": the questions of the new `unasserted` entries
    summary: str = ""
    criteria: dict[str, dict[str, Any]] = field(default_factory=dict)  # criterion -> {tests, proof}
    excerpt: str = ""  # the failure text behind `reason`, for the next prompt
    superseded: frozenset[str] = frozenset()  # stale tests (L4-OPS-015) this red step removed or broke on purpose
    held: HeldCheck | None = None  # status "held": a check L4 could not decide (L4-IMP-063)
    check: Literal["full", "targeted"] = "full"  # how this red step ran its tests (L4-IMP-120)
    files: tuple[str, ...] = ()  # a targeted red's new test files, as `task.red_ok` records them (L4-IMP-121)
    required: frozenset[str] = frozenset()  # every id green must pass (L4-IMP-124): the step's own and the window's
    earlier: Mapping[str, str] = field(default_factory=dict)  # an id of an earlier red step -> its red commit
    dropped: tuple[str, ...] = ()  # earlier ids that the red commit's report lacks: no test to pass (L4-IMP-124)
    dropped_recorded: bool = False  # `run_green` wrote their `tests.superseded{reason: "removed"}` once


@dataclass(frozen=True)
class RequiredRed:
    """What green requires of the red tests of a task (`required_red`): `ids` every id to pass, `earlier` the ones of an
    earlier red step with the commit of that step, `dropped` the earlier ids that no longer exist."""

    ids: frozenset[str]
    earlier: Mapping[str, str]
    dropped: tuple[str, ...]


@dataclass(frozen=True)
class StaleTests:
    """The tests a reopened task's red step may replace (L4-OPS-015): base test id -> the stale criterion ids it traces,
    and the changes (`reopen.stale_changes`) the red prompt shows."""

    tests: Mapping[str, tuple[str, ...]]
    changes: tuple[Mapping[str, Any], ...]


@dataclass
class GreenOutcome:
    status: Status | Literal["held"]
    reason: str = ""
    sha: str | None = None
    questions: Sequence[ResultQuestion] = field(default_factory=list)
    clauses: tuple[ClauseAsk, ...] = ()  # status "blocked": the questions of the new `unasserted` entries
    summary: str = ""
    excerpt: str = ""  # the failure text behind `reason`, for the next prompt
    hung: tuple[HungTest, ...] = ()  # tests of the gate run that hit the per-test limit (SPEC L4-GAT-004)
    held: HeldCheck | None = None  # status "held": the test-at-red run could not decide (L4-IMP-063)
    near_pass: NearPass | None = None  # status "failed": every test passed, only a static gate failed (L4-IMP-100)


def gate_hung(gate: GateResult) -> list[HungTest]:
    """The tests that hit `gates.test_timeout` in this gate run. The log is read only when the run ended without a
    complete report (a hard hang ends it), so a normal run costs nothing."""
    log = ""
    if gate.report is None or gate.timed_out or gate.exit_code == HANG_EXIT:
        try:
            log = gate.log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            log = ""
    return hung_tests(gate.report, log)


def hang_reason(hung: Sequence[HungTest]) -> str:
    return (
        f"{'a test' if len(hung) == 1 else 'tests'} hung and hit the per-test limit (gates.test_timeout): "
        f"{_list([h.id for h in hung])}"
    )


def hang_excerpt(hung: Sequence[HungTest]) -> str:
    """Where each hung test was waiting, for the next prompt (bounded)."""
    return "\n\n".join(f"{h.id} was waiting here:\n{h.frame[-HANG_FRAME_CHARS:]}" for h in hung if h.frame)


def _matches(globs: Sequence[str], path: str) -> bool:
    return any(glob_match(glob, path) for glob in globs)


def _list(ids: Sequence[str]) -> str:
    shown = ", ".join(sorted(ids)[:MAX_LISTED])
    return shown + (f" (+{len(ids) - MAX_LISTED} more)" if len(ids) > MAX_LISTED else "")


def new_test_ids(base: TestReport, head: TestReport) -> set[str]:
    return set(head.tests) - set(base.tests)


def stale_tests(base: TestReport, stale_ids: Collection[str]) -> dict[str, tuple[str, ...]]:
    """The tests of the base report whose trace (`trace_ids`: the `l4` marker and the ids in the name, L4-CRT-002)
    holds a stale criterion id, each with those ids (L4-OPS-015, design D14 "Stale tests"). Nothing for no stale id."""
    if not stale_ids:
        return {}
    found = {i: tuple(sorted(trace_ids(c) & set(stale_ids))) for i, c in base.tests.items()}
    return {i: ids for i, ids in found.items() if ids}


def stale_for(wb: Workbench, task: Task, base: TestReport) -> StaleTests | None:
    """The stale tests of `task` at the base of its red step: those that trace an id `tasks.reopened` recorded for it
    (`pending_stale`) and no `task.done` has cleared. None when there are none: every other test stays protected."""
    changes = pending_stale(_ledger_events(wb), task.key)
    tests = stale_tests(base, {str(c["old_id"]) for c in changes})
    return StaleTests(tests, tuple(changes)) if tests else None


def unchanged_criteria(wb: Workbench, task: Task, base: TestReport) -> frozenset[str]:
    """The criteria whose tests already exist and that a spec edit left alone, for the red step of a reopened task
    (L4-OPS-015): the ids the base tests trace, less the NEW ids of the changed criteria. Empty for a task no
    `tasks.reopened` holds open: a normal red step needs a new test for every criterion it cites."""
    events = _ledger_events(wb)
    if not is_reopened(events, task.key):
        return frozenset()
    changed = {str(c["new_id"]) for c in pending_stale(events, task.key) if c.get("new_id")}
    return frozenset({i for case in base.tests.values() for i in trace_ids(case)} - changed)


def unchanged_on_base(
    wb: Workbench,
    criteria: Sequence[Criterion],
    base_report: TestReport,
    report: TestReport,
    changed: Collection[str] = (),
) -> dict[str, tuple[str, ...]]:
    """The criteria that are *unchanged on the base* (L4-IMP-093) and the tests that show it, for the red step of any
    task: the ids that the verifier's pass-to-pass rule holds (L4-VER-009: the same id and the same text in the archived
    specs at the unit base, read from git through `spec_baseline` and `unchanged_ids`, the verifier's own helpers), each
    with the sorted ids of the tests of `base_report` that trace it, passed there and pass in `report`, and trace at
    most `verifier.max_criteria_per_test` of the unit's criteria at red. A criterion with no such test is left out. A
    fix unit's tasks run with the fix unit as `wb.ref`, but the verifier reads the family as its parent does, so a
    criterion counts only when both readings are unchanged. `criteria` is `wb.provider.criteria(wb.ref)`. `changed`:
    the report ids of the tests red changed in place (the named ones): they are no evidence of the base, whatever
    they now assert."""
    baseline = spec_baseline(wb.git, wb.ref.framework, wb.provider, unit_base(wb))
    readings = [criteria]
    parent = getattr(wb.provider, "parent", None)
    if parent is not None and parent != wb.ref:  # a fix unit: the verifier reads the criteria as the parent's reading
        readings.append(wb.provider.criteria(parent))
    unchanged = frozenset(c.id for c in criteria)
    for reading in readings:
        unchanged &= unchanged_ids(reading, baseline)
    if not unchanged:
        return {}
    universe = cap_universe(wb.provider, {c.id for c in criteria})
    cap = wb.cfg.verifier.max_criteria_per_test
    found: dict[str, tuple[str, ...]] = {}
    for criterion in sorted(unchanged):
        tests = sorted(
            i for i, before in base_report.tests.items()
            if before.status == "passed" and criterion in trace_ids(before) and i not in changed
            and i in report.tests and report.tests[i].status == "passed"
            and criterion in (traced := trace_ids(report.tests[i])) and len(traced & universe) <= cap
        )  # fmt: skip
        if tests:
            found[criterion] = tuple(tests)
    return found


def cited_criteria(provider: Any, ref: UnitRef, links: Sequence[str]) -> dict[str, str]:
    """id -> alias of the criteria a Kiro leaf's `_Requirements:_` links name, read on the task's OWN unit (a fix unit
    cites the numbers of its own `bugfix.md` items, never the parent's `Req 2.1`). Empty for an OpenSpec task, which
    has no links, and for links that name no criterion (L4-KSP-012, kiro-prompt-context D8)."""
    return {c.id: c.alias for c in linked_criteria(own_criteria(provider, ref), links)}


def _first_line(case: TestCase) -> str:
    return (case.message.splitlines() or [case.status])[0][:80]


_IMPORT_ADVICE = (
    "A test that blocks an import on purpose sees the code under test raise it: catch `ImportError` (and "
    "`SystemExit`) in the test and call `pytest.fail(...)` with what should have happened"
)
_ERROR_NAME = re.compile(r"\b(?:\w+\.)*([A-Z]\w*(?:Error|Exit|Exception))\b")


def _error_name(case: TestCase) -> str:
    found = _ERROR_NAME.search((case.message.splitlines() or [""])[0])
    return found.group(1) if found else ""


def _red_advice(head: TestReport, wrong: Sequence[str], rules: TraceRules | None = None) -> str:
    """The retry advice for tests that fail by the wrong kind of error, by exception name, each piece once (live
    M1.8 job 5561: an import error was told to add a guarded stub for a TypeError). The wording follows the test
    gate (`rules`, from `trace_rules`; pytest when absent); the import advice is Python's and only pytest gets it."""
    rules = rules or trace_rules("pytest")
    pytest_gate = rules.advice_other == trace_rules("pytest").advice_other
    imports = {"ImportError", "ModuleNotFoundError", "SystemExit"} if pytest_gate else set()
    names = {_error_name(head.tests[i]) for i in wrong}
    advice = []
    if names & imports:
        advice.append(_IMPORT_ADVICE)
    if "TypeError" in names:
        advice.append(rules.advice_guarded)
    if names - imports - {"TypeError"}:
        advice.append(rules.advice_other)
    return ". ".join(advice)


ALREADY_SATISFIED = "already_satisfied"  # what `tdd_exemption.reason` of a red step that adds no test starts with

NO_NEW_TEST = (
    "no new test: no test with a new name was added. Editing or re-tagging an existing test creates no new test; "
    "write a new test function (a new name) for each criterion. If the behaviour already exists, the new tests pass "
    "against it: report `tdd_exemption: already_satisfied` and the harness checks that they discriminate. If every "
    "criterion this task cites is already traced by passing tests (an earlier task wrote them), add no test and "
    'report `criteria_ids` and `tdd_exemption: {reason: "already_satisfied by <task>"}`'
)


NAMED_NOT_NEW = (
    "no new test: the test the task names does not count as a new test: add the new test the criterion needs as well"
)


def _unfit(
    head: TestReport,
    ids: Sequence[str],
    failure_kinds: bool,
    rules: TraceRules | None,
    subject: str,
    why: Callable[[Sequence[str]], str],
) -> RedVerdict | None:
    """The verdict against the tests `ids` of a red run that hang, or (with `failure_kinds`) fail with an error that is
    neither an assertion nor `NotImplementedError`; None when they are fit. `subject` opens the reason."""
    hung = sorted(
        i for i in ids if head.tests[i].status in ("failed", "error") and TIMEOUT_MARKER in head.tests[i].message
    )
    if hung:  # `Failed: l4-test-timeout:` reads as an assertion, but a test that hangs in red proves nothing (W-D1)
        return RedVerdict(
            False,
            f"{subject} hang instead of failing: {_list(hung)}. A red test fails fast: bound every blocking read and "
            "let the missing behaviour fail an assertion or raise NotImplementedError",
            why(hung),
        )
    wrong = sorted(
        i for i in ids if head.tests[i].status in ("failed", "error") and head.tests[i].failure_kind in (None, "other")
    )
    if failure_kinds and wrong:
        shown = "; ".join(f"{i} ({_first_line(head.tests[i])})" for i in wrong[:MAX_LISTED])
        return RedVerdict(
            False,
            f"{subject} fail with an error that is neither an assertion nor NotImplementedError: {shown}. "
            + _red_advice(head, wrong, rules),
            why(wrong),
        )
    return None


def classify_red(
    base: TestReport,
    head: TestReport,
    *,
    test_files_changed: bool,
    tests_added: Sequence[str] = (),
    failure_kinds: bool = False,
    allowed_passing: Collection[str] = (),
    excerpt: Excerpter | None = None,
    rules: TraceRules | None = None,
    superseded: Collection[str] = (),
    named_changed: Collection[tuple[str, str]] = (),
    named_other: Collection[str] = (),
    named_unchanged: Collection[str] = (),
    named_proofs: Collection[str] = (),
    answer_edited: Collection[str] = (),
) -> RedVerdict:
    """The failure reasons, in order (design D3.4); the first that holds is returned. `superseded`: the stale tests
    of a reopened task (`stale_tests`, L4-OPS-015) may be gone or fail, they are not regressions. `named_changed`:
    `(path, name)` of the existing tests the task's reviewed text names and that this red step changed in place
    (L4-IMP-082): they may fail after red like a red test, so they are no regression either. `named_other`: the report
    ids of the named tests of another language that this red step changed in place (L4-IMP-089): each must fail in
    `head` (one that passes cannot be checked by the AST, so the attempt fails); one gone from `head` is a regression.
    `named_unchanged`: the named tests of another language that fail at red and that red changed neither in their own
    lines nor in their file's shared lines: when one of them is among the regressed ids of `red broke existing tests`,
    the reason says why and what to do (L4-IMP-089). `named_proofs`: the changed named tests that count for a cited
    criterion (`named_tracing`, L4-IMP-093): a step with no new test and one of them is no "no new test" step.
    `answer_edited`: the report ids of the task's own earlier red tests that this step changed in place under a person's
    answer (`answer_edit.red_grant`, L4-IMP-123, D4): each counts as a new test, in the "no new test" rule, in the
    passing check and in the failure kind, and none is a regression, even one that passed at the step's base (another
    task's code can make it pass). `allowed_passing`: the new tests of a confirmed pre-satisfied criterion may pass.
    `failure_kinds`: every other new test must fail by assertion or with the stub's NotImplementedError; any other
    error is reported by name (SPEC check 3). `excerpt` turns the named tests into the failure text of the retry
    prompt."""

    def why(ids: Sequence[str]) -> str:
        return excerpt(head, ids) if excerpt is not None else ""

    new = new_test_ids(base, head) | {i for i in answer_edited if i in head.tests}
    broken_modules = set(head.collection_errors) - set(base.collection_errors)
    if not new and not test_files_changed and not tests_added and not broken_modules:
        return RedVerdict(False, "no tests added")
    unproven = sorted(i for i in named_other if i in head.tests and head.tests[i].status not in ("failed", "error"))
    if unproven:  # the change must assert something the code does not do yet
        return RedVerdict(False, f"a test the task names was changed but does not fail at red: {_list(unproven)}")
    named_failing = sorted(i for i in named_other if i in head.tests)
    if bad := _unfit(head, named_failing, failure_kinds, rules, "tests the task names", why):
        return bad
    regressed = sorted(
        i for i in base.ids_with("passed")
        if (i not in head.tests or head.tests[i].status != "passed") and i not in superseded
        and not any(names_test_id(i, path, name) for path, name in named_changed)
        and not (i in named_other and i in head.tests) and i not in answer_edited
    )  # fmt: skip
    if not new and not broken_modules and regressed:  # live M1.11 job 5810: an existing test edited in place
        return RedVerdict(
            False,
            f"no new test: existing tests were changed and now fail: {_list(regressed)}. A red test is a new test "
            "with a new name; a test that passed at the base must still pass",
            why(regressed),
        )
    if broken_modules:
        return RedVerdict(False, f"tests not collected individually: {_list(sorted(broken_modules))}")
    if not new and not named_proofs:  # every test was collected, none has a name the base did not have (Kiro e2e H2)
        return RedVerdict(False, NAMED_NOT_NEW if named_changed or named_other else NO_NEW_TEST)
    passing = sorted(i for i in new if head.tests[i].status in ("passed", "skipped") and i not in allowed_passing)
    if passing:
        return RedVerdict(False, f"new tests passed before implementation: {_list(passing)}")
    if bad := _unfit(head, sorted(new), failure_kinds, rules, "new tests", why):
        return bad
    if regressed:
        hint = next((i for i in regressed if i in named_unchanged), None)
        more = (
            f"; the task names {hint}, but red changed neither its lines nor the lines of its file outside the tests: "
            "change the test, or a constant or helper of its own file that it reads"
            if hint is not None
            else ""
        )
        return RedVerdict(
            False, f"red broke existing tests: {_list(regressed)}{more}", why(regressed), regressed=tuple(regressed)
        )
    return RedVerdict(True)


class GreenWhy(tuple):  # type: ignore[type-arg]
    """`(reason, ids)` of `green_failures`, a plain pair for every reader that unpacks or compares it, with `regressed`:
    the ids of the reason `green broke existing tests`, empty for any other reason (L4-IMP-105: the structured marker
    that lets a step re-run its gate, so no caller reads the text of a reason)."""

    regressed: tuple[str, ...] = ()


def green_failures(
    base: TestReport, red_ids: Sequence[str], gate: GateResult, superseded: Collection[str] = (),
    earlier: Mapping[str, str] | None = None,
) -> "GreenWhy":  # fmt: skip
    """Why the green gate run is not acceptable (empty when it is), and the ids of the tests the reason names.
    `superseded`: the stale tests the red step replaced (L4-OPS-015) are not regressions. `earlier`: the ids of earlier
    red steps of the task with their red commit (L4-IMP-124): a failing one is named with its step. The result is that
    pair, with `regressed` set for `green broke existing tests` (L4-IMP-105)."""
    reason, ids, regressed = _green_judged(base, red_ids, gate, superseded, earlier or {})
    found = GreenWhy((reason, ids))
    found.regressed = regressed
    return found


EARLIER_RED_HINT = (
    "if no change of the code can make an earlier test pass, report status blocked with a question that names its file"
)


def _earlier_failing(failing: Sequence[str], earlier: Mapping[str, str]) -> str:
    """The clause that names the earlier red step of the failing ids that it wrote (L4-IMP-124); empty for none."""
    mine = [i for i in failing if i in earlier]
    if not mine:
        return ""
    commits = list(dict.fromkeys(earlier[i][:10] for i in sorted(mine)))
    where = f"red commit{'s' if len(commits) > 1 else ''} {', '.join(commits)}"
    return f"; written by an earlier red step of this task ({where}): {_list(mine)}; {EARLIER_RED_HINT}"


def _green_judged(
    base: TestReport, red_ids: Sequence[str], gate: GateResult, superseded: Collection[str],
    earlier: Mapping[str, str],
) -> tuple[str, list[str], tuple[str, ...]]:  # fmt: skip
    report = gate.report
    if hung := gate_hung(gate):
        return hang_reason(hung), [h.id for h in hung], ()
    if gate.timed_out:
        return gate.reason, [], ()
    if report is None:
        return f"the test gate produced no readable report ({gate.reason})", [], ()
    if report.collection_errors:
        return f"tests not collected: {_list(report.collection_errors)}", [], ()
    if report.executed == 0:
        return "vacuous: 0 tests executed", [], ()
    red_ids = list(dict.fromkeys(fold_subtest_id(i) for i in red_ids))  # a subtest is its test (L4-GAT-006)
    failing = [i for i in red_ids if i not in report.tests or report.tests[i].status != "passed"]
    if failing:
        return f"red tests still failing: {_list(failing)}{_earlier_failing(failing, earlier)}", failing, ()
    regressed = [
        i for i in base.ids_with("passed")
        if (i not in report.tests or report.tests[i].status != "passed") and i not in superseded
    ]  # fmt: skip
    if regressed:
        return f"green broke existing tests: {_list(regressed)}", regressed, tuple(regressed)
    known = set(base.tests) | set(red_ids)
    added = [i for i, c in report.tests.items() if i not in known and c.status in ("failed", "error")]
    if added:  # SPEC 7.2 green (b): no new failures relative to the base
        return f"new failing tests added in green: {_list(added)}", added, ()
    return "", [], ()


def check_green(base: TestReport, red_ids: Sequence[str], gate: GateResult) -> str:
    """Why the green gate run is not acceptable; empty when it is."""
    return green_failures(base, red_ids, gate)[0]


def excerpter(wb: Workbench) -> Excerpter:
    """The failure text of named tests of a report, as the retry prompt shows it (decision 1): paths relative to the
    worktree, the gate's tmp root masked, the workbench's redactor applied."""
    return lambda report, ids: failure_excerpt(
        report, ids, worktree=wb.worktree, tmp_root=wb.unit_cache / "gate-tmp", redact=wb.redactor.redact_text
    )


def run_setup(wb: Workbench) -> None:
    """G2: dependencies are installed before the baseline and before every agent step, with the network shared and
    the unit's cache writable, because the agent sandbox cannot download and `uv run` cannot write its cache.
    Not repeated at a HEAD it already ran at when no agent has touched the checkout since."""
    head = wb.head()
    if wb.setup_at == head:
        return
    if not wb.seed_checked:  # a unit whose uv cache is new starts from the project's seed (M1.11 W10)
        wb.seed_checked = True
        ensure_uv_seed(wb)
    for command in wb.cfg.gates.setup:
        result = wb.run_gate("setup", command, network=True, builds_env=True)
        if result.status != "pass":
            raise SetupFailed(f"gates.setup failed ({result.reason}); see {result.log_path}")
    wb.setup_at = head
    check_coverage_after_setup(wb)


def check_coverage_after_setup(wb: Workbench) -> None:
    """COV-001 once the project environment exists (live M1.6 job 5535: the CI doctor runs before `gates.setup` creates
    `.venv`, so its check said `skip`). The first `gates.setup` of a workbench is followed by one `import coverage` with
    the interpreter the unit gate runs, as a gate (the same sandbox as the tests). The answer is a `doctor.check` event
    and a console line; it never fails the run (a missing coverage.py makes diff coverage `not_run` with its own
    reason, and the evidence says so)."""
    if wb.coverage_checked or wb.cfg.verifier.evidence.diff_coverage.mode == "off" or not wb.cfg.gates.setup:
        return  # no setup commands: the environment is the repository's own, which the doctor looked at already
    wb.coverage_checked = True
    path = wb.host_env.get("PATH")
    python = project_python(wb.cfg, wb.worktree, lambda name: shutil.which(name, path=path))
    if python is None and not is_python_gate(wb.cfg.gates.test.command):
        status, message = "skip", "no python test gate: diff coverage does not apply"
    elif python is None:
        status, message = "skip", "no project interpreter after gates.setup (gates.test.command or .venv/bin/python)"
    else:
        shown = python.relative_to(wb.worktree).as_posix() if python.is_relative_to(wb.worktree) else str(python)
        done = wb.run_gate("coverage-check", shlex.join([shown, "-c", "import coverage"]))
        if done.status == "pass":
            status, message = "pass", f"coverage.py imports in {shown}"
        else:
            status = "fail"
            message = f"coverage.py is not importable by {shown}: diff coverage will be recorded not_run"
    if status == "fail":
        log.warning("%s: COV-001: %s; add coverage to the project's dev dependencies", wb.ref.id, message)
    wb.emit("doctor.check", id="COV-001", status=status, message=message, when="after gates.setup")


def run_static_gates(wb: Workbench, *, tag: str = "") -> dict[tuple[str, str], str]:
    """Every `gates.lint` and `gates.typecheck` command, none skipped: {(gate, command): failure text}, empty when all
    pass. The text carries the head and the summary line of the (already redacted) log, bounded and with repeated
    lines kept once (`lint_excerpt`), so the agent can fix what the linter said."""
    failures: dict[tuple[str, str], str] = {}
    for name, commands in (("lint", wb.cfg.gates.lint), ("typecheck", wb.cfg.gates.typecheck)):
        for command in commands:
            result = wb.run_gate(f"{name}{tag}", command)
            if result.status != "pass":
                log_text = result.log_path.read_text(encoding="utf-8", errors="replace")[-MAX_LOG_READ_CHARS:]
                failures[(name, command)] = (
                    f"{name} gate `{command}` failed ({result.reason}):\n{lint_excerpt(log_text)}"
                )
    return failures


def static_baseline(wb: Workbench, base_sha: str) -> dict[tuple[str, str], str]:
    """L4-IMP-002/003: the static gates at the step base, once per commit. A gate that fails here is not the agent's
    to fix: only a gate that passed at the base can make a step fail."""
    if base_sha not in wb.static_baselines:
        with wb.at_clean_head():
            wb.static_baselines[base_sha] = run_static_gates(wb, tag="-baseline")
    return wb.static_baselines[base_sha]


def worse_static_gates(wb: Workbench, base_sha: str, phase: Phase) -> str:
    """Failure text of the static gates that passed at `base_sha` and fail now; empty when nothing got worse. Gates
    that already failed at the base are recorded as a `gate.static_baseline_failed` warning and do not count."""
    inherited = static_baseline(wb, base_sha)
    now = run_static_gates(wb)
    for key, text in now.items():
        if key in inherited:
            wb.emit("gate.static_baseline_failed", phase=phase, name=key[0], command=key[1], output=text)
    return "\n".join(text for key, text in now.items() if key not in inherited)


def _reusable_change(wb: Workbench, path: str) -> bool:
    """A path the baseline reuse (L4-IMP-088) does not count as a change of the tree: the unit's ledger, its
    `tasks.md` and its held files, which the green commit and the closing of parents write after the gate."""
    return path == wb.ledger_rel or path == f"{wb.unit_rel}/tasks.md" or path.startswith(f"{wb.unit_rel}/.l4/held/")


def reused_baseline(wb: Workbench, base_sha: str, task: str | None) -> TestReport | None:
    """L4-IMP-088 D2: the report of the last accepted green gate of this job when its configuration is the same and the
    tree it tested differs from the base's only in the unit's ledger, `tasks.md` and held files. Recorded as
    `gate.reused`; None (the baseline is measured) in every other case."""
    kept = wb.last_tested
    if kept is None or kept.digest != wb.gate_digest():
        return None
    try:
        raw = wb.git.run("diff-tree", "-r", "--no-renames", "--name-only", "-z", kept.tree, f"{base_sha}^{{tree}}")
    except GitError:
        return None
    if not all(_reusable_change(wb, path) for path in raw.stdout.split("\0") if path):
        return None
    wb.baselines[base_sha] = kept.report
    wb.emit("gate.reused", name="baseline", **{"from": "test"}, task=task, source_sha=kept.sha, tree=kept.tree)
    return kept.report


def baseline(wb: Workbench, base_sha: str, *, task: str | None = None) -> TestReport:
    """The test gate at the step base, once per commit. Failing tests are recorded, not fatal: red compares sets. The
    report of the last accepted green gate stands for it when the tree is the same (`reused_baseline`)."""
    if base_sha in wb.baselines:
        return wb.baselines[base_sha]
    if (reused := reused_baseline(wb, base_sha, task)) is not None:
        return reused
    with wb.at_clean_head():
        run_setup(wb)
        gate = wb.run_gate("baseline", wb.cfg.gates.test.command, reports=wb.cfg.gates.test.reports)
    if gate.report is None:
        raise BaselineFailed(f"the test gate cannot run at the base: {gate.reason}")
    if gate.report.collection_errors:
        raise BaselineFailed(f"tests do not collect at the base: {_list(gate.report.collection_errors)}")
    wb.baselines[base_sha] = gate.report
    return gate.report


def _answers(wb: Workbench, task: Task) -> RenderedAnswers:
    """The answered questions that hold this task, read from the file as it is now (SPEC L4-CLR-006)."""
    file = QuestionsFile.load(wb.ref.path / QUESTIONS_FILENAME)
    if file is None:
        return RenderedAnswers("", ())
    scope = task_scope(wb.provider.tasks(wb.ref), task.key)
    fix = wb.event_context.get("fix_unit")  # a fix unit's records are in its parent's ledger, under its name
    events, unit_git = (_answer_events(wb) if fix else read_ledger(wb.ref.path).events), wb.git.at(wb.ref.path)
    return render_answer_blocks(
        file.questions, wb.redactor.redact_text, tasks=scope,
        actor_of=lambda question: answer_actor(unit_git, wb.ref.path, question, events, fix_unit=fix),
    )  # fmt: skip


MAX_REASON = 1000  # one failure headline of an escalation block, cut (escalate-and-note D9)


def _changes_note(previous: PreviousAttempt, carried: NearPass | None) -> str:
    """What became of the uncommitted changes of the agent an escalation block describes: gone, unless the near pass
    (L4-IMP-100) in the checkout is that agent's. `previous_attempt` outlives the attempt that set it, so a near pass
    of another profile says nothing about these changes. A limit or silent block never has the carry: the limited
    agent's changes were discarded, whatever the checkout holds."""
    if carried is not None and carried.profile == previous.profile:
        return f"Its uncommitted changes from attempt {carried.attempt} are in the checkout (see the near pass block)"
    return "Its uncommitted changes were discarded"


def _escalation_block(previous: PreviousAttempt, carried: NearPass | None = None) -> tuple[tuple[str, str], ...]:
    """The block for the profile that an escalation gave the step to: who failed, how often, and why, oldest first."""
    clean = (re.sub(r"[^A-Za-z0-9._-]", "_", v) for v in (previous.profile, previous.phase or ""))
    who, phase = clean
    lines = [
        f"The agent before you (profile {previous.profile}) failed the {previous.phase} step of this task "
        f"{len(previous.failures)} times, so the harness gave the step to you. {_changes_note(previous, carried)}; the "
        "commits already on the branch are kept. You start from the checkout as it is now, in a new "
        "session, with no transcript of those attempts. The harness rejected them for these reasons, oldest first:",
        *(f"{n}. ({profile}) {reason[:MAX_REASON]}" for n, (profile, reason) in enumerate(previous.failures, 1)),
    ]
    attrs = f'kind="previous-attempt" profile="{who}" reason="escalation" phase="{phase}"'
    return (("previous attempt", f"<l4:data {attrs}>\n{defuse(chr(10).join(lines))}\n</l4:data>"),)


def _previous_attempt_block(
    wb: Workbench, task: Task, phase: str | None = None, carried: NearPass | None = None
) -> tuple[tuple[str, str], ...]:
    """After a mid-run fallback, the task's next step starts in a fresh session: say who ran before and why it
    stopped (implementer-tdd-loop 2.25, reduced: no transcript). After an escalation, only the steps of the phase
    that failed are told (escalate-and-note D9)."""
    previous = wb.previous_attempt
    if previous is None or previous.task != task.key:
        return ()
    if previous.why == "escalation":
        return _escalation_block(previous, carried) if previous.phase == phase else ()
    stopped = f"stopped on a {previous.limit_kind} limit while working on this task"
    if previous.limit_kind in STALL_KINDS:  # L4-IMP-087, L4-IMP-116: said as it happened, never in the agent's words
        said = {"silent": "went silent", "idle": "went idle", "time": "ran out of time"}[previous.limit_kind]
        quiet = previous.detail or f"no output for {wb.cfg.implementer.idle_timeout}"  # the raised limit, if it was
        stopped = f"{said}: {quiet}, so L4 stopped it, while working on this task"
    text = (
        f"The agent before you (profile {previous.profile}) {stopped}. "
        "Its uncommitted changes were discarded; the commits already on the branch are kept. You start "
        "from the checkout as it is now, in a new session, with no transcript of that attempt."
    )
    who, why = (re.sub(r"[^A-Za-z0-9._-]", "_", v) for v in (previous.profile, previous.limit_kind))
    block = f'<l4:data kind="previous-attempt" profile="{who}" limit="{why}">\n{defuse(text)}\n</l4:data>'
    return (("previous attempt", block),)


def _near_pass_block(carried: NearPass, shown: bool = True) -> tuple[tuple[str, str], ...]:
    """L4-IMP-100: the attempt whose changes are in the checkout passed every test and failed only its static gates.
    `shown`: the prompt holds the previous failure, which is those gates' output. After a limit's fallback it holds
    none (the attempt before was the limited one), and the agent runs the gates to read what they report
    (L4-IMP-098)."""
    who = re.sub(r"[^A-Za-z0-9._-]", "_", carried.profile)
    gates = " and ".join(carried.gates)
    output = (
        "their output is under the previous failure" if shown
        else "this prompt does not hold their output: run them to read what they report"
    )  # fmt: skip
    text = (
        f"Attempt {carried.attempt} of this task (profile {carried.profile}) passed every test of the test gate, and "
        f"its {gates} gate{'s' * (len(carried.gates) > 1)} failed; {output}. Its "
        "changes are in the checkout as uncommitted changes on the red commit. Fix what those gates report and keep "
        "the rest unless a fix needs it. You start in a new session, with no transcript of that attempt."
    )
    attrs = f'kind="near-pass" attempt="{carried.attempt}" profile="{who}"'
    return (("near pass", f"<l4:data {attrs}>\n{defuse(text)}\n</l4:data>"),)


ACCEPTED_RULE = (
    "The specification of this unit has these gaps, which a person accepted. Where the specification is silent, follow "
    "the person's reason. Say in notes_for_verifier how you handled each one, by its id."
)


FORCE_RULE = (
    "A person accepted the specification of this unit without a readiness review: no model checked it before this "
    "run. Where the specification is silent or unclear, follow the person's reason."
)


def accepted_block(items: Sequence[Mapping[str, Any]]) -> str:
    """The data block `accepted review findings` (L4-YOLO-028, L4-YOLO-062): the rule, then per item the person's reason
    and the findings as `F-... [criterion] text`; an item a person force-accepted without a review has no findings and
    gives `Accepted without review (<by>): <reason>` under `FORCE_RULE`. Empty when there is nothing to say."""
    lines: list[str] = []
    forced = gaps = False
    for item in items:
        findings = item.get("findings") or ()
        who = f" ({item['by']})" if item.get("by") else ""
        if item.get("force") is True:
            forced = True
            lines += ["", f"Accepted without review{who}: {item['reason']}"]
        if not findings:
            continue
        gaps = True
        lines += ["", f"Reason{who}: {item['reason']}"]
        lines += [f"{f['id']} [{f['criterion']}] {f['text']}" for f in findings]
    rules = [*([FORCE_RULE] if forced else []), *([ACCEPTED_RULE] if gaps else [])]
    return data_block("accepted review findings", "\n".join([*rules, *lines])) if lines else ""


def _accepted(wb: Workbench) -> tuple[tuple[str, str], ...]:
    """The accepted review findings the run wrote into the unit folder (`.l4/review-accepted.json`) as a block."""
    block = accepted_block(read_accepted(wb.ref.path))
    return (("accepted review findings", block),) if block else ()


def _lessons(wb: Workbench, task: Task, changed: Sequence[str] | None = None) -> Injection:
    """The lessons that apply to the task, as a data block (SPEC L4-MEM-003); one `lessons.injected` event when any."""
    paths = task_paths(task.title, [*wb.branch_changed_files(), *wb.changed_files()] if changed is None else changed)
    injection = inject_for_task(wb.worktree, wb.cfg.memory, paths, writer=wb, redact=wb.redactor.redact_text)
    for problem in injection.skipped:
        log.warning("%s: lessons: %s", wb.ref.id, problem.message)
    return injection


def _note_sha(note: RetryNote, redact: Callable[[str], str]) -> str:
    """The hash of the note block, of its redacted text (SCN-OPS-28)."""
    return hashlib.sha256(note_block(note, redact=redact)[1].encode("utf-8")).hexdigest()


def named_listing(named: NamedTests) -> tuple[str, ...]:
    """`path::name` of each existing test red may change in place, as the red prompt lists them."""
    python = (f"{path}::{name.replace('.', '::')}" for path, name in named.tests)
    return (*python, *(f"{path}::{test.partition('::')[2]}" for path, test in named.other))


def _prompt(
    wb: Workbench,
    role: Phase,
    task: Task,
    previous_failure: str | None,
    unfreeze: Unfreeze | None = None,
    adds_tests: bool = False,
    stale: StaleTests | None = None,
    attempt: int = 1,
    ci_job: str | None = None,
    named: NamedTests | None = None,
    repair: Sequence[str] = (),
    carried: NearPass | None = None,
    *,
    answer_edit: AnswerEdit | None = None,
    browser_tests: Sequence[str] = (),
    failing: str = "",
    retake_tests: bool = False,
) -> str:
    answers = _answers(wb, task)
    changed = [*wb.branch_changed_files(), *wb.changed_files()]
    lessons = _lessons(wb, task, changed)
    own = getattr(wb.provider, "own_tasks", wb.provider.tasks)  # a fix unit's tasks.md holds its own tasks only
    inputs = prompt_inputs(
        root=wb.worktree, provider=wb.provider, ref=wb.ref, task=task, tasks=own(wb.ref), changed=changed,
        cfg=wb.cfg, profile_name=wb.selected.profile_name, profile=wb.selected.profile,
    )  # fmt: skip
    redact = wb.redactor.redact_text
    note = retry_note(_ledger_events(wb), task.key, wb.event_context.get("fix_unit"), redact=redact)  # D11
    ctx = PromptContext(
        unit_id=wb.ref.id, adapter=wb.selected.profile.adapter or "", task_key=task.key, task_title=task.title,
        task_links=task.links, source_files=inputs.source_files, conventions=inputs.conventions,
        task_block=inputs.task_block, unit_rel=inputs.unit_rel, budget_source=inputs.budget_source,
        criteria=inputs.criteria, own_criteria=inputs.own_criteria,
        gate_command=wb.cfg.gates.test.command, previous_failure=previous_failure,
        max_criteria_per_test=wb.cfg.verifier.max_criteria_per_test,
        result_path=Path(RESULT_ALIAS_PATH) if wb.impl.capabilities().schema_mode == "prompt_contract" else None,
        context_budget_tokens=inputs.budget_tokens, window_tokens=inputs.window_tokens,
        static_gate_commands=(*wb.cfg.gates.lint, *wb.cfg.gates.typecheck), run_ledger=wb.ledger_rel,
        e2e_dir=e2e_test_dir(wb.cfg.gates.e2e, wb.worktree) if e2e_configured(wb.cfg) else None,
        e2e_frozen=e2e_configured(wb.cfg)
        and _matches(wb.cfg.tdd.test_globs, f"{e2e_test_dir(wb.cfg.gates.e2e, wb.worktree).rstrip('/')}/test_probe.py"),
        e2e_base_url_env=wb.cfg.verifier.playwright.base_url_env,
        unfrozen=tuple((p, g.question) for g in unfreeze.grants if g.question for p in g.paths) if unfreeze else (),
        named=tuple(sorted({p for g in unfreeze.grants if g.reason == "named_by_task" for p in g.paths}))
        if unfreeze
        else (),
        adds_tests=adds_tests, repair_tests=tuple(repair), browser_tests=tuple(browser_tests),
        retake_tests=retake_tests and role == "single" and adds_tests,
        failing_tests=failing if role == "single" else "",
        gate_env_ci=tuple(f"{name}={value}" for name, value in sorted(gate_ci_env(wb.host_env).items())),
        ci_job=ci_job if role == "single" else None,
        stale_tests=tuple(sorted(stale.tests)) if stale else (), stale_changes=tuple(stale.changes) if stale else (),
        named_existing=named_listing(named) if named else (),
        named_kept=named.kept if named else (),
        answer_edits=answer_edit.listing() if answer_edit is not None and role == "red" else (),
        data_blocks=(
            *((("answered questions", answers.text),) if answers.text else ()),
            *((("lessons", lessons.block),) if lessons.block else ()),
            *_accepted(wb),
            *accepted_tests_block(wb, role, task),
            *_previous_attempt_block(wb, task, role, carried),
            *(_near_pass_block(carried, previous_failure is not None) if carried is not None else ()),
            *((note_block(note, redact=redact),) if note is not None else ()),
        ),
    )  # fmt: skip
    rendered = render_prompt(role, ctx)
    text = wb.redactor.redact_text(rendered.text)  # L4-OBS-002: prompts too; the hash is of what is sent
    wb.emit(
        "prompt.rendered", role=role, task=task.key, sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
        template_version=rendered.template_version, sources=list(rendered.sources),
        budget_tokens=rendered.budget_tokens, budget_source=rendered.budget_source, steering=inputs.steering,
        answers=[{"id": qid, "answer_sha256": digest} for qid, digest in answers.consumed],  # L4-QMD-006
        lessons=list(lessons.ids),
        **({"retry_note": {"event": note.event, "ts": note.ts, "sha256": _note_sha(note, redact)}} if note else {}),
    )  # fmt: skip
    if rendered.over_window and inputs.window_tokens:  # the never-cut parts alone do not fit: nothing can be squeezed
        wb.emit(
            "prompt.over_window", role=role, task=task.key, attempt=attempt, window_tokens=inputs.window_tokens,
            prompt_tokens=len(rendered.text) // CHARS_PER_TOKEN,
        )  # fmt: skip
    if rendered.cuts:  # L4-IMP-052: what the prompt does not show whole, by path
        wb.emit(
            "prompt.truncated", role=role, task=task.key, attempt=attempt, budget_tokens=rendered.budget_tokens,
            sources=[c.as_dict() for c in rendered.cuts],
        )  # fmt: skip
    return text


# L4-IMP-114, L4-IMP-115: why a stall that could have been a limit of its profile stayed a failed attempt
STALL_AGAIN = "{kind}: already once for this task"
STALL_NO_OTHER = "{kind}: no other profile can take the step"
MAX_DISCARDED_PATHS = 20  # L4-IMP-116: the files a stall limit's discard names in its record

# L4-IMP-099: the agent's own run of a gate command, in its sandbox and under the runner's load, can take longer than
# the harness's, so the idle limit of an adapter that cannot show an open call is the longest gate run times this, plus
# this
IDLE_FLOOR_FACTOR = 1.5
IDLE_FLOOR_MARGIN_S = 60


def idle_limit(wb: Workbench, idle_s: int, step_limit_s: int) -> tuple[int, tuple[str, int] | None]:
    """L4-IMP-099: (the idle limit of an implementer step in seconds, the gate that raised it and its whole seconds).
    `implementer.idle_timeout` unless the adapter's stream reader cannot show an open tool call and a gate run of this
    unit run was measured: then the larger of it and the longest run's floor, the floor capped at the step's
    wall-clock limit (the cap never lowers the limit below `implementer.idle_timeout`)."""
    if not idle_s or wb.impl.capabilities().open_calls or wb.gate_peak is None:
        return idle_s, None
    name, seconds = wb.gate_peak
    floor = math.ceil(IDLE_FLOOR_FACTOR * seconds) + IDLE_FLOOR_MARGIN_S
    limit_s = max(idle_s, min(floor, step_limit_s))
    return limit_s, (name, round(seconds)) if limit_s > idle_s else None


def _stalled_before(wb: Workbench, task: Task) -> bool:
    """L4-IMP-114: has this task already had a stall limit in its window: any profile, any kind, any run of the unit?
    The window is the one that counts attempts (`deadline.window`): a checkpoint of the task, a retry, a resume or a
    restart ends it; a renewal does not. A stall limit is an `agent.idle` with `as_limit` true (or, in a ledger of an
    earlier release that had no such field, with `silent` true: the silent stop) or an `agent.time_limit` with
    `as_limit` true."""
    fix_unit = wb.event_context.get("fix_unit")
    for event in deadline.window(_ledger_events(wb), task.key, fix_unit=fix_unit):
        data = event.data
        if data.get("task") != task.key or data.get("fix_unit") != fix_unit:
            continue
        if event.type == "agent.idle" and (data["as_limit"] if "as_limit" in data else data.get("silent")) is True:
            return True
        if event.type == "agent.time_limit" and data.get("as_limit") is True:
            return True
    return False


def _stall_kind(run: RunResult, watch: ActivityWatch, beat: Beat) -> Literal["silent", "idle", "time"] | None:
    """L4-IMP-112: the kind of the stall that ended the step, None when it was not one. The soft deadline's cancel is
    status `cancelled`, so it never gets here. An idle stop that crossed the wall-clock limit in the grace after its
    SIGINT keeps the idle mark and so its idle kind."""
    if run.status != "timeout":
        return None
    if watch.stopped_idle_s is None:
        return "time"
    return "silent" if beat.counts and beat.tool_calls == 0 else "idle"  # L4-IMP-087: a reader counted none


def _stall_decision(wb: Workbench, task: Task, role: Phase, kind: str) -> tuple[bool, str | None, StallPlan | None]:
    """(is it a limit of the profile, why not, the owner's plan) of a stall (L4-IMP-112, L4-IMP-114, L4-IMP-115). A
    chain of one profile has nothing to move to: a failed attempt with no reason, as before. A silent stop needs no
    replacement (L4-IMP-087); the other kinds need a later profile, when the workbench's owner can say."""
    if len(wb.cfg.roles.implementer) <= 1:
        return False, None, None
    if _stalled_before(wb, task):  # or every profile of the chain could park the task, whichever way it stalls
        return False, STALL_AGAIN.format(kind=kind), None
    plan = wb.stall_plan(task, role) if wb.stall_plan is not None else None
    if plan is not None and kind != "silent" and not plan.replaceable:
        return False, STALL_NO_OTHER.format(kind=kind), None
    return True, None, plan


def agent_step(
    wb: Workbench, role: Phase, task: Task, attempt: int, previous_failure: str | None,
    unfreeze: Unfreeze | None = None, *, adds_tests: bool = False, stale: StaleTests | None = None,
    ci_job: str | None = None, named: NamedTests | None = None, repair: Sequence[str] = (),
    carry: NearPass | None = None, browser_tests: Sequence[str] = (), failing: str = "", retake_tests: bool = False,
    answer_edit: AnswerEdit | None = None,
) -> StepOutcome:  # fmt: skip
    """Run the implementer once in the agent sandbox, put protected paths back, and read its result. Raises
    `RoleLimit` when the agent says it is out of quota or logged out. `carry`: a near pass (L4-IMP-100) whose changes
    the agent starts from, as uncommitted changes."""
    base = wb.head()  # the revert resets to this commit: it must be taken before the agent runs
    wrong_encoding: list[EncodingChange] = []
    granted = config_grant(wb, task, role)  # what a person's answer opens, before the agent runs
    spec = wb.agent_spec()
    tmp = wb.reset_agent_tmp()
    trace = trace_env(wb.cfg.gates.test_timeout_seconds())
    extra = cache_env(spec) | dict(getattr(wb.impl, "extra_env", {})) | trace  # the step's private caches (L4-SEC-039)
    key = re.sub(r"[^A-Za-z0-9._-]", "_", task.key)
    stem, again = f"{key}-{role}-{attempt}", 1
    while (published := wb.agent_log_paths(stem)[1]).exists() or published.with_suffix(".prompt.md").exists():
        again += 1  # the task ran again in this run (a clarifier answered): keep the earlier step's files too
        stem = f"{key}-{role}-{attempt}-r{again}"
    raw_events, published = wb.agent_log_paths(stem)
    try:
        # inside the guarded block: whatever raises after the carry is applied still runs the guards below. After the
        # grant, which `replay_step` computes before it applies a step too
        carried = apply_near_pass(wb, task.key, attempt, carry)  # no replay guard: the agent edits on top of it
        prompt = _prompt(
            wb,
            role,
            task,
            previous_failure,
            unfreeze,
            adds_tests,
            stale,
            attempt,
            ci_job,
            named,
            repair,
            carried,
            browser_tests=browser_tests,
            failing=failing,
            retake_tests=retake_tests,
            answer_edit=answer_edit,
        )
        wb.publish_prompt(published, prompt)
        # L4-IMP-019: a prompt-contract adapter hands over the object as written; the harness alone validates it
        prompt_contract = wb.impl.capabilities().schema_mode == "prompt_contract"
        env = build_agent_env(wb.host_env, spec, extra=extra)
        impl_cfg = wb.cfg.implementer
        fix_unit = wb.event_context.get("fix_unit")
        tag = f"[{fix_unit}] " if isinstance(fix_unit, str) and fix_unit else ""
        profile = wb.selected.profile_name

        def on_beat(beat: Beat) -> None:  # L4-IMP-023: a console and log line, never a ledger event
            beat_log.info(
                "%s %stask %s %s attempt %s: %s %s", wb.ref.id, tag, task.key, role, attempt, profile, beat_text(beat)
            )

        idle_s = duration_seconds(impl_cfg.idle_timeout)
        watch = ActivityWatch(duration_seconds(impl_cfg.heartbeat), on_beat)  # clock: time.monotonic, the runner's
        request = RunRequest(
            profile=wb.selected.profile, role="implementer", cwd=wb.worktree,
            prompt=prompt, result_path=tmp / "result.json", raw_events_path=raw_events,
            env=env, result_schema=None if prompt_contract else RESULT_SCHEMA, mcp_servers=wb.mcp_servers(env),
            permission_policy=PermissionPolicy(
                "implement", gate_prefix=wb.cfg.gates.test.command,
                static_commands=(*wb.cfg.gates.lint, *wb.cfg.gates.typecheck),
            ),
            wrap=lambda argv, env, cwd=None: wb.sandbox.wrap(argv, spec, env, cwd),
            watch=watch, host_env=wb.host_env,
        )  # fmt: skip
        limit_s, raised_by = idle_limit(wb, idle_s, request.timeout_s)  # L4-IMP-099: the step's limit is the request's
        request.stall_timeout_s = float(limit_s) if limit_s else None
        resultalias.link(wb.worktree, tmp)  # the short path a prompt-contract adapter writes its result to (MAG)
        with wb.wip_snapshots(task.key, role, attempt) as box:
            run = wb.impl.run(request)
            stopped = run.status == "cancelled" and deadline.fired()  # not a signal from CI: the soft deadline
            box.status = "deadline" if stopped else run.status
    finally:
        try:
            resultalias.drop(wb.worktree)  # before the revert, any gate and any commit: it is never part of the work
        finally:  # a drop that fails must not skip the revert of the protected paths
            wb.publish_agent_logs(raw_events, published)
            wb.setup_at = None  # the agent may have changed the environment: the next step installs again
            wb.last_tested = None  # ... and the tree: the next baseline is measured (L4-IMP-088)
            # also on an exception: whatever the agent left behind must not be committed or folded by a later step
            wb.discard_scratch()
            wb.settle_serena_project(base)
            revert_protected(wb.git, wb.protected, base, events=wb, excludes=wb.excludes)
            revert_gate_config(wb, task, base, phase=role, opened=granted.paths, attempt=attempt)
            try:
                # L4-SEC-042: a cookie that names another encoding hides code from the checks, in a file of any step
                wrong_encoding = revert_python_encoding(wb, base, phase=role, task=task.key, attempt=attempt)
            finally:  # a guard that raises must not skip the two that follow
                wb.restore_ledger(task=task.key, phase=role, attempt=attempt)
                # L4-SEC-036: what the step wrote into `.venv` or `node_modules` decides later verdicts and no guard
                # sees it: an environment that differs from the one setup built is removed, and setup builds it again
                wb.check_env(wb.worktree, phase=role, changed=wb.changed_files())
    beat = watch.snapshot(watch.clock())
    stall = _stall_kind(run, watch, beat)
    as_limit, why, plan = False, None, None
    if stall is not None:
        as_limit, why, plan = _stall_decision(wb, task, role, stall)
    reached = f"the agent step reached its time limit ({ago(request.timeout_s)})"
    quiet = f"no output for {ago(limit_s) if raised_by else impl_cfg.idle_timeout}"
    excerpt = reached if stall == "time" else quiet
    if stall == "idle" and beat.counts:
        excerpt += f" after {beat.tool_calls} tool calls"
    # what the stall's record adds: its kind, whether it was a limit, why not, and what the step left
    stalled: dict[str, Any] = {}
    if stall is not None:
        stalled = {"kind": stall, "as_limit": as_limit, **({"reason": why} if why else {})}
        if as_limit:  # L4-IMP-113: after the cleanup above: what the step left uncommitted, which the move discards
            left = sorted(p for p in wb.changed_files() if p != wb.ledger_rel)
            stalled |= {"discarded_files": len(left), "discarded_paths": left[:MAX_DISCARDED_PATHS]}
    if watch.stopped_idle_s is not None:  # L4-IMP-024: before `agent.finished`
        wb.emit(
            "agent.idle", task=task.key, phase=role, attempt=attempt, profile=profile,
            silent_s=round(watch.stopped_idle_s), silent=as_limit and stall == "silent", limit_s=limit_s,
            **({"tool_calls": beat.tool_calls} if beat.counts else {}),
            **({"raised_by": {"gate": raised_by[0], "seconds": raised_by[1]}} if raised_by else {}),
            **stalled,
        )  # fmt: skip
    elif stall == "time":  # L4-IMP-116: the wall-clock limit has a record of its own, and no `agent.idle`
        wb.emit(
            "agent.time_limit", task=task.key, phase=role, attempt=attempt, profile=profile, limit_s=request.timeout_s,
            **({"tool_calls": beat.tool_calls} if beat.counts else {}), **stalled,
        )  # fmt: skip
    wb.emit(
        "agent.finished", task=task.key, phase=role, status=run.status, exit_code=run.exit_code, detail=run.detail,
        model=run.model_resolved, input_tokens=run.usage.input_tokens, output_tokens=run.usage.output_tokens,
        **denial_facts(run), **context_peak_facts(run),
    )  # fmt: skip
    wb.served_model = run.model_resolved  # who a question raised from this step is asked by (L4-DLG-002)
    for rejected in run.tool_rejections:  # SPEC §8.3: a policy-rejected call the JSON stream omits
        wb.emit("agent.tool_rejected", task=task.key, phase=role, **rejected)
    if run.session_id:
        wb.emit("agent.session", profile=wb.selected.profile_name, session_id=run.session_id)
    if run.usage.cost_usd is not None:
        wb.emit("budget.cost", usd=run.usage.cost_usd, profile=wb.selected.profile_name, task=task.key)
    if run.usage.credits is not None:  # plan credits, labelled with their source: never summed into the dollars
        wb.emit(
            "budget.cost", credits=round(run.usage.credits, 6), credits_source=run.usage.credits_source,
            profile=wb.selected.profile_name, task=task.key,
        )  # fmt: skip
    if stopped:  # after the cleanup, `agent.finished` and the reported cost: `run_unit` hands the step back (D5)
        raise deadline.DeadlineReached("during", during="agent")
    if run.status in LIMIT_STATUSES:
        raise RoleLimit(run, carried)
    # a stall that is a limit of the profile: the limit path cools it and moves on, with no failed attempt
    if stall is not None and as_limit:
        spent = plan.veto if plan is not None else None
        if run.limit is not None:  # a limit the adapter found is kept, and never hands the step to a spent profile
            raise RoleLimit(replace(run, limit=replace(run.limit, veto=spent)) if spent is not None else run, carried)
        signal = LimitSignal(
            wb.selected.profile.adapter or "unknown", wb.selected.profile.model, stall, None,
            "run.timeout" if stall == "time" else "run.idle", excerpt,
            veto=plan.refusing(stall) if plan is not None else None,
        )  # fmt: skip
        raise RoleLimit(replace(run, limit=signal, detail=excerpt), carried)
    if run.status != "ok" and run.result_problem is None:
        reason = f"the agent step ended with status {run.status}: {run.detail or 'no detail'}"
        if run.status == "timeout":
            reason = f"the agent step reached its time limit ({ago(request.timeout_s)})"
            if watch.stopped_idle_s is not None:
                shown = f"{impl_cfg.idle_timeout} (implementer.idle_timeout)"
                if raised_by:  # L4-IMP-099
                    adapter = wb.selected.profile.adapter or "unknown"
                    shown = (
                        f"{ago(limit_s)} (implementer.idle_timeout {impl_cfg.idle_timeout}, raised to the longest "
                        f"gate run of this run plus a margin, because {adapter} shows no open tool call)"
                    )
                reason = f"the agent showed no activity for {shown}, so L4 stopped it"
        # a prompt-contract adapter validated the result file (`agents/contract.py`): its detail names the paths
        invalid = run.status != "timeout" and (run.detail or "").startswith("result invalid")
        return StepOutcome("failed", reason=reason, excerpt=result_values_line(RESULT_SCHEMA, role) if invalid else "")
    if wrong_encoding:  # before any result is read: a blocked or invalid result does not excuse the file
        return StepOutcome("failed", reason=encoding_reason(wrong_encoding))
    values = result_values_line(RESULT_SCHEMA, role)
    found = find_result(run)
    if found is None:  # D7: the only result failure
        missing = "no result file and no result object in the final message"
        if not prompt_contract:
            missing = f"{run.detail + '; ' if run.detail else ''}no result object in the final message"
        reason = f"the agent's result is invalid: no result was delivered ({missing})"
        return StepOutcome("failed", reason=reason, excerpt=values)
    changed = sorted(p for p in wb.changed_files() if p != wb.ledger_rel)
    normalized = normalize(found, StepFacts(role, task.key, changed, run.last_message))
    if normalized.fixes:
        wb.emit(
            "result.normalized", task=task.key, phase=role, attempt=attempt, source=found.source,
            fixes=[fix.as_event() for fix in normalized.fixes],
        )  # fmt: skip
    try:
        result = parse_result(normalized.obj)
    except ResultInvalid as exc:  # a defect of the normalizer: the attempt fails, the gates never see it
        return StepOutcome("failed", reason=f"the agent's result is invalid: {exc}", excerpt=values)
    # L4-IMP-095: an item the normalization dropped, or one that names a criterion the unit does not have, is a failed
    # attempt that tells the agent (nothing is asked, so nothing is left to stop a loop of questions); a new entry is a
    # blocked step
    criteria = wb.provider.criteria(wb.ref) if result.unasserted or normalized.problems else ()
    if problems := [*normalized.problems, *foreign_problems(result.unasserted, criteria)]:
        reason = f"the agent's result is invalid: {'; '.join(problems)}"
        return StepOutcome("failed", reason=reason, excerpt=f"{unasserted_excerpt(problems, criteria)}\n{values}")
    split = split_clauses(wb, task, result.unasserted)
    if result.status == "blocked" or split.new:
        dropped = sum(f.count or 0 for f in normalized.fixes if f.field == "questions" and f.fix == "dropped")
        asks = tuple(clause_question(task, role, entry, criteria) for entry in split.new)
        return StepOutcome("blocked", result, dropped_questions=dropped, clauses=asks)
    if hits := worktree_secrets(wb.git, wb.redactor, changed):  # L4-SEC-008: before any gate or commit
        for hit in hits:
            wb.emit("guard.secret", path=hit.path, kind=hit.kind, task=task.key, phase=role, attempt=attempt)
        return StepOutcome("failed", reason=step_secret_reason(hits))
    return StepOutcome("ok", result)


def step_or_replay(
    wb: Workbench, role: Phase, task: Task, attempt: int, previous_failure: str | None,
    unfreeze: Unfreeze | None = None, *, adds_tests: bool = False, stale: StaleTests | None = None,
    ci_job: str | None = None, named: NamedTests | None = None, repair: Sequence[str] = (),
    carry: NearPass | None = None, browser_tests: Sequence[str] = (), failing: str = "", retake_tests: bool = False,
    answer_edit: AnswerEdit | None = None,
) -> StepOutcome:  # fmt: skip
    """The step of `role`: an agent step, or, when a person accepted the question that held this step, the saved step
    replayed without an agent (L4-IMP-065). A saved step that cannot be replayed is a hold with a new question. A
    replay comes before a near pass `carry`, which is then dropped (L4-IMP-100)."""
    wb.commit_agent = None
    wb.replay_question = None  # an accept of a saved step takes effect only in its replay
    wb.replay_patch_sha256 = None
    close_replay_guard(wb)
    wb.replay_links = {}
    wb.replay_expected = {}
    found = find_replay(wb, role, task, attempt=attempt)
    if found is None:
        return agent_step(
            wb,
            role,
            task,
            attempt,
            previous_failure,
            unfreeze,
            adds_tests=adds_tests,
            stale=stale,
            ci_job=ci_job,
            named=named,
            repair=repair,
            carry=carry,
            browser_tests=browser_tests,
            failing=failing,
            retake_tests=retake_tests,
            answer_edit=answer_edit,
        )
    drop_near_pass(wb, task.key, attempt, carry, "replay")  # a found step to replay, refused or not, comes first
    if isinstance(found, Refused):
        return StepOutcome("held", held=found.held)
    return replay_step(wb, role, task, attempt, found)


def context_peak_facts(run: RunResult) -> dict[str, Any]:
    """L4-FAC-011: the largest context the run reached, for the fields that the adapter reports."""
    usage = run.usage
    return {
        key: value
        for key, value in (
            ("context_peak_tokens", usage.context_peak_tokens), ("context_peak_percent", usage.context_peak_percent),
        )
        if value is not None
    }  # fmt: skip


def _suppressions(result: ImplementerResult) -> list[dict[str, Any]]:
    return [declared.model_dump() for declared in result.suppressions]


def _red_commit_message(wb: Workbench, task: Task, *, already_satisfied: bool) -> str:
    what = f"{task.key} already satisfied" if already_satisfied else f"red for {task.key}"
    return f"test({wb.ref.name}): {what} [skip ci]"


def red_note(base_report: TestReport) -> Callable[[TestReport], dict]:
    """Design D9: the keys that `gate.finished` of a red test gate gets. `{"red_new_failing": n}` when at least one
    test fails and every failing test is new and failed by assertion or `NotImplementedError` without the hang marker,
    and the report has no collection error that the base report lacks; else `{}`. It changes no verdict."""

    def note(report: TestReport) -> dict:
        failing = sorted(i for i in report.tests if report.tests[i].status in ("failed", "error"))
        if not failing or set(report.collection_errors) - set(base_report.collection_errors):
            return {}
        new = new_test_ids(base_report, report)
        for i in failing:
            case = report.tests[i]
            if i not in new or case.failure_kind in (None, "other") or TIMEOUT_MARKER in case.message:
                return {}
        return {"red_new_failing": len(failing)}

    return note


_PREEXISTING_ADVICE = (
    "A red step adds new tests with new names. Leave every existing test as it is, and the fixtures, helpers, "
    "constants and marks it uses in its file: give a new fixture or helper a new name, or put the new tests in a new "
    "file. A statement that is not a plain definition (a call at import, a computed constant, a logger) reaches every "
    "test of its file: compute the value inside the new test, or put the new tests in a new file. If an existing test "
    "is wrong, report status blocked with a question that names it. A test that the task's text or a criterion names "
    "(path::name) may be changed in place; name it there if it must change. An existing test that this task's own red "
    "step wrote, and that a person's answer to your question named, may be changed in place too: the prompt lists it "
    'under "Existing tests this answer lets you correct".'
)


def _preexisting_changes(wb: Workbench, task: Task, base: str, stale: StaleTests | None) -> list[Tampered]:
    """The tests that existed at `base` and that this red step changed, bound again or deleted, in the test files it
    changed (compared per test on the AST, L4-IMP-045..047; a deleted test that is the same definition in a new place
    is moved, not deleted). A `[test-infra]` task is exempt, and so are the stale tests of a reopened task."""
    if has_human_tag(wb.ref.path, task.title, "test-infra"):
        return []
    root, tdd = wb.worktree, wb.cfg.tdd
    changed = changed_paths(wb.git, base, excludes=wb.excludes)
    paths = sorted(p for p in changed if p.endswith(".py") and _matches(tdd.test_globs, p))

    def now(path: str) -> str | None:
        target = root / path
        if target.is_symlink() or not target.is_file():
            return None
        return target.read_text(encoding="utf-8", errors="replace")

    def then(path: str) -> str:
        if not changed[path]:
            return ""
        done = wb.git.run("show", f"{base}:{path}", check=False)
        return done.stdout if done.returncode == 0 else ""

    found: list[Tampered] = []
    deleted: dict[tuple[str, str], str] = {}
    added: dict[tuple[str, str], str] = {}
    for path in paths:
        before, after = then(path), now(path)
        was = facts_of(before) or {}
        for t in compare(path, before, after):
            if t.kind == "deleted":
                deleted[path, t.name] = (was[t.name].definition, was[t.name].closure)
            found.append(t)
        if after is not None and (new := facts_of(after)):
            added |= {
                (path, n): (f.definition, f.closure)
                for n, f in new.items()
                if f.test and not (n in was and was[n].test)
            }
    gone = moved(deleted, added)
    stale_ids = list(stale.tests) if stale else []
    return [
        t
        for t in found
        if (t.path, t.name) not in gone and not any(names_test_id(i, t.path, t.name) for i in stale_ids)
    ]


def split_named(found: Sequence[Tampered], named: NamedTests) -> tuple[list[Tampered], list[Tampered]]:
    """(still rejected, named tests changed in place). A named test red changed in place is allowed (L4-IMP-082); one
    that red deleted, bound again or left unparsable is not."""
    pairs = set(named.tests)
    allowed = [t for t in found if t.kind == "changed" and (t.path, t.name) in pairs]
    return [t for t in found if t not in allowed], allowed


def _answer_ids(changed: Sequence[Tampered], base: TestReport, head: TestReport) -> set[str]:
    """The report ids, of the base run and of the step's own, that name an own test red changed in place under an answer
    (by file and qualified name `module[.Class]::function`, never by the function name alone): a parametrised test gives
    several, and an old id that the step no longer reports is one of them."""
    wanted = {test_id(t.path, t.name) for t in changed}
    return {i for i in {*base.tests, *head.tests} if own_red.qualified(i) in wanted} if wanted else set()


def split_answered(found: Sequence[Tampered], grant: AnswerEdit) -> tuple[list[Tampered], list[Tampered]]:
    """(still rejected, own tests changed in place). A test that a person's answer grants (`answer_edit.red_grant`,
    matched by file and qualified name) and that red changed in place is allowed (L4-IMP-123); one that red deleted,
    bound again or left unparsable is not, and neither is any test outside the grant."""
    pairs = set(grant.tests)
    allowed = [t for t in found if t.kind == "changed" and (t.path, t.name) in pairs]
    return [t for t in found if t not in allowed], allowed


def preexisting_test_changes(
    wb: Workbench, task: Task, base: str, stale: StaleTests | None, named: NamedTests | None = None,
    answered: AnswerEdit | None = None,
) -> list[Tampered]:  # fmt: skip
    """L4-IMP-048: the tests that existed at `base` and that this red step changed, bound again or deleted (see
    `_preexisting_changes`). `named`: a test the task's reviewed text names may be changed in place, never removed.
    `answered`: so may an own test that a person's answer grants (L4-IMP-123)."""
    rest = split_named(_preexisting_changes(wb, task, base, stale), named or NamedTests())[0]
    return split_answered(rest, answered)[0] if answered is not None else rest


def named_other_changed(
    wb: Workbench, base: str, named: NamedTests, base_report: TestReport, report: TestReport
) -> list[str]:
    """The report ids of the named tests of another language (L4-IMP-089) that red changed in place, in `named.other`
    order: (1) the lines of the test (`test_locate.window`) differ between `base` and the work tree; or (2) they are the
    same, the test fails (`failed` or `error`) in `report`, and the lines of its file outside every test
    (`test_locate.outside_tests`, over the names of `base_report` at the base and of `report` in the work tree) differ:
    a constant, a fixture or a helper the test reads. A test that still passes is unchanged whatever else the file got
    (a red step that only adds tests or imports); a test whose lines are not found in either version, a symlink and a
    missing file are not changed in place."""
    changed: list[str] = []
    paths: list[str] | None = None  # the base tree's files, read once and only when a shared-lines check needs them
    for path, test in named.other:
        name = test.partition("::")[2]
        target = wb.worktree / path
        if target.is_symlink() or not target.is_file():
            continue
        shown = wb.git.run("show", f"{base}:{path}", check=False)
        if shown.returncode != 0:
            continue
        after_text = target.read_text(encoding="utf-8", errors="replace")
        before, after = window(shown.stdout, name), window(after_text, name)
        if before is None or after is None:
            continue
        if before != after:
            changed.append(test)
        elif test in report.tests and report.tests[test].status in ("failed", "error"):
            if paths is None:
                paths = wb.git.run("ls-tree", "-r", "--name-only", base).stdout.splitlines()
            if outside_tests(shown.stdout, test_names_of(path, base_report.tests, paths)) != outside_tests(
                after_text, test_names_of(path, report.tests, paths)
            ):
                changed.append(test)
    return changed


@dataclass(frozen=True)
class NamedTracing:
    """`counted`: the changed named tests that trace like a new test (report id -> its case); `refused`: report id ->
    why a changed named test that traces one of the unit's criteria does not count (L4-IMP-093)."""

    counted: dict[str, TestCase] = field(default_factory=dict)
    refused: dict[str, str] = field(default_factory=dict)


def named_tracing(
    python_changed: Sequence[Tampered],
    other_changed: Collection[str],
    base_report: TestReport,
    report: TestReport,
    family: Collection[str],
    universe: Collection[str],
    cap: int,
) -> NamedTracing:
    """Which report ids of the tests the task names, that red changed in place, count as the red test of the criteria
    they trace (L4-IMP-093, design D1). `python_changed`: the named Python tests red changed, each matching the report
    ids `names_test_id` maps to it (a parametrised test gives several, each judged alone); `other_changed`: the report
    ids of the named tests of another language it changed (`named_other_changed`). A test counts when it passed in
    `base_report` (green then makes it pass again), fails at red by assertion (not an error, `NotImplementedError` or a
    hang), traces one of the unit's `family` criteria and traces at most `cap` of the `universe`. A changed test that
    traces none of the family is in neither map; one that meets that and not the rest is refused, with the first
    reason in that order."""
    known, wide = set(family), set(universe)
    found = NamedTracing()
    for test in sorted(report.tests):
        if test not in other_changed and not any(names_test_id(test, t.path, t.name) for t in python_changed):
            continue
        case = report.tests[test]
        traced = trace_ids(case)
        if not traced & known:
            continue
        before = base_report.tests.get(test)
        if before is None or before.status != "passed":
            found.refused[test] = "it did not pass before this step"
        elif case.status in ("failed", "error") and TIMEOUT_MARKER in case.message:
            found.refused[test] = "it hangs at red"
        elif not fails_on_zero(case):
            found.refused[test] = "it does not fail by assertion at red"
        elif len(traced & wide) > cap:
            found.refused[test] = f"it traces more than {cap} of this unit's criteria"
        else:
            found.counted[test] = case
    return found


def _preexisting_reason(found: Sequence[Tampered]) -> str:
    shown = "; ".join(f"{t.path}::{t.name} ({t.why})" for t in found[:MAX_LISTED])
    more = f" (+{len(found) - MAX_LISTED} more)" if len(found) > MAX_LISTED else ""
    return f"red changed tests that existed before this step: {shown}{more}"


def _reject_preexisting(wb: Workbench, found: Sequence[Tampered]) -> RedOutcome:
    """The attempt fails: one `guard.test_tamper` per file, nothing kept, and a reason and an excerpt that say what to
    do (putting the file back would also drop the new tests the agent appended to it, and the guard never edits an
    agent's file in place, L4-IMP-002)."""
    for path in sorted({t.path for t in found}):
        mine = [t for t in found if t.path == path]
        wb.emit(
            "guard.test_tamper", phase="red", path=path, rule="pre-existing test", action="rejected",
            tests=[t.name for t in mine], why="; ".join(f"{t.name}: {t.why}" for t in mine),
        )  # fmt: skip
    wb.discard_changes()
    lines = "\n".join(f"- {t.path}::{t.name}: {t.why}" for t in found)
    return RedOutcome("failed", _preexisting_reason(found), excerpt=f"{_PREEXISTING_ADVICE}\n{lines}")


VIA_HUMAN_OVERRIDE = "human_override"
VIA_AGENT_OVERRIDE = "agent_override"  # an agent answered, where clarifier.answer_by_agents allows it
VIA_DELEGATE_OVERRIDE = "delegate_override"  # the delegate answered (L4-DLG-010)
VIA_UNCHANGED_SPEC = "unchanged_spec"  # the base specs confirm a criterion they hold unchanged, no run (L4-IMP-093)


def override_via(override: Override) -> str:
    if override.by == "delegate":
        return VIA_DELEGATE_OVERRIDE
    return VIA_AGENT_OVERRIDE if override.by == "agent" else VIA_HUMAN_OVERRIDE


def override_who(override: Override) -> dict[str, str]:
    """The model and the CLI of a delegate's accept, for the records the judge and the report read; nothing for
    anyone else (a person's and an agent's records are as they were)."""
    if override.by != "delegate":
        return {}
    return {k: v for k, v in (("model", override.model), ("cli", override.cli)) if v}


def _via(
    criterion: str,
    earlier: Mapping[str, EarlierRed],
    based: BaseRunResult,
    confirmation: PreSatisfied,
    overridden: Mapping[str, Override] | None = None,
    by_spec: Collection[str] = (),
) -> dict:
    """How a pre-satisfied criterion was confirmed, for `criterion.pre_satisfied`: nothing for the zero-value run.
    `by_spec`: the criteria the base specs confirmed (L4-IMP-093)."""
    if overridden and criterion in overridden:
        return {
            "via": override_via(overridden[criterion]),
            "question": overridden[criterion].question,
            **override_who(overridden[criterion]),
        }
    if criterion in by_spec:
        return {"via": VIA_UNCHANGED_SPEC}
    if criterion in earlier:
        return {"via": VIA}
    if criterion in confirmation.confirmed:
        return {}
    if criterion in based.confirmed:
        return {"via": BASE_VIA}
    return {"via": VIA_NOT_APPLICABLE} if criterion in confirmation.not_applicable else {}


def _runs_of(confirmation: PreSatisfied, based: BaseRunResult) -> tuple[str, ...]:
    """The gate runs a pre-satisfied check made, for the ledger and the question: the zero-value run (once, and once
    more for each rerun that kept functions) when `confirmation.ran`, and the base run when it was made."""
    made = based.base_sha and not based.reason.startswith("base run skipped")
    zero = ("test-presatisfied",) * (1 + confirmation.reruns) if confirmation.ran else ()
    return zero + (("test-base-run",) if made else ())


def _kept_of(kept: Mapping[str, Sequence[str]]) -> tuple[str, ...]:
    return tuple(f"{path}::{qual}" for path, quals in kept.items() for qual in quals)[:50]


def _accept(wb: Workbench, task: Task, check: str, used: Mapping[str, Override], key: str = "criteria") -> None:
    """`check.accepted` for each question whose `accept` carried subjects of this step (design D8)."""
    by_question: dict[str, tuple[Override, list[str]]] = {}
    for subject, override in sorted(used.items()):
        by_question.setdefault(override.question, (override, []))[1].append(subject)
    for question, (override, subjects) in by_question.items():
        wb.emit("check.accepted", task=task.key, check=check, question=question, answer_sha256=override.answer_sha256,
                by=override.by, **override_who(override), **{key: subjects})  # fmt: skip


def _decide_pre_satisfied(
    wb: Workbench,
    task: Task,
    candidates: Mapping[str, Sequence[str]],
    confirmation: PreSatisfied,
    based: BaseRunResult,
    result: ImplementerResult,
    refuse: Callable[[], RedOutcome | None] = lambda: None,
) -> tuple[RedOutcome | None, dict[str, Override]]:
    """What the zero-value run and the base run leave of the pre-satisfied candidates (design D2, D3, D7, D8): a
    refuted criterion fails the attempt (the message lists the inconclusive ones apart); only inconclusive ones hold
    the task, except the ones a person's `accept` covers, which count on the evidence of the real run. Returns the
    outcome that ends the step, or None and the overrides that carried criteria. `refuse` runs right before a hold is
    taken: a step the tamper check refuses is never held, so a person is not asked to accept it (L4-IMP-065)."""
    decision = combine(confirmation, based)
    if decision.refuted:
        wb.discard_changes()
        return RedOutcome("failed", decision.message), {}
    if not decision.inconclusive:
        return None, {}
    overrides = {
        c: o
        for c, o in accepted_overrides(wb, task.key, "pre_satisfied").items()
        if c in candidates and o.covers(candidates[c])  # the answer was about those tests, not a later other one
    }
    open_ = sorted(c for c in decision.inconclusive if c not in overrides)
    if open_:
        if (refused := refuse()) is not None:
            return refused, {}
        held = HeldCheck(
            task.key, "red", "pre_satisfied", tuple(open_), tuple(sorted({t for c in open_ for t in candidates[c]})),
            decision.inconclusive[open_[0]], _runs_of(confirmation, based), _kept_of(confirmation.kept),
        )  # fmt: skip
        held = capture(wb, held, result)  # before the discard: an accept replays this step (L4-IMP-065)
        wb.discard_changes()
        return RedOutcome("held", held=held), {}
    return None, {c: overrides[c] for c in decision.inconclusive}


@dataclass(frozen=True)
class _RedRun:
    """The test run a red step's checks judge: the gate that gives its timing and notes, the report (for a targeted run
    the base report with the new failing tests added, L4-GAT-008) and which check made it."""

    gate: GateResult
    report: TestReport
    check: Literal["full", "targeted"]
    files: tuple[str, ...] = ()

    def recorded(self, wb: Workbench) -> dict[str, Any]:
        if wb.cfg.gates.test.red_check != "targeted":
            return {}  # a `full` configuration writes none of the new keys, so its ledger is a 0.4.60 ledger
        return {"check": self.check, **({"files": list(self.files)} if self.check == "targeted" else {})}


def _red_test_run(
    wb: Workbench, task: Task, attempt: int, base: str, base_report: TestReport, reset: Callable[[], bool] | None,
    tampered: Callable[[str], RedOutcome | None], *, listed: NamedTests, stale: StaleTests | None, scope: RedScope,
) -> _RedRun | RedOutcome:  # fmt: skip
    """The test run of a red step (L4-IMP-117, L4-IMP-118, L4-GAT-009): with `gates.test.red_check: targeted` and an
    eligible step, the targeted run of its new files, used when it is complete; every other step, and one whose targeted
    run cannot decide, runs the whole suite as a `full` configuration does and records why."""
    cfg = wb.cfg.gates.test
    if cfg.red_check == "targeted":
        choice = red_check.choose(
            wb.cfg, wb.worktree, switched=red_check.unit_switched(_ledger_events(wb)),
            named=bool(listed.tests or listed.other), stale=stale is not None, base_report=base_report, scope=scope,
            changed=changed_paths(wb.git, base, excludes=wb.excludes), ledger_rel=wb.ledger_rel,
        )  # fmt: skip
        if isinstance(choice, Targeted):
            command = red_check.targeted_command(cfg.targeted, choice.files)
            gate = wb.run_gate("test-targeted", command, reports=cfg.reports, note=red_note(base_report))
            if (out := tampered("targeted test run")) is not None:
                return out
            if gate.timed_out:  # a new test that hangs is red's to fix: no second, longer run
                wb.discard_changes()
                return RedOutcome("failed", f"the test gate produced no readable report ({gate.reason})")
            tracked = [p for p in wb.git.run("ls-files", "-z").stdout.split("\0") if p]
            paths = {*tracked, *choice.files}
            found = red_check.unusable(base_report, gate.report, choice.files, paths, reason=gate.reason)
            if found is None:
                assert gate.report is not None
                return _RedRun(gate, red_check.with_targeted(base_report, gate.report), "targeted", choice.files)
            if reset is not None:  # the whole run starts on the tree the step had before the targeted run
                reset()  # a failed put-back does not stop it: the tree is then as after an agent step
            choice = Full(*found)
        wb.emit("task.red_check_full", task=task.key, attempt=attempt, why=choice.why, detail=choice.detail)
    gate = wb.run_gate("test", cfg.command, reports=cfg.reports, note=red_note(base_report))
    if (out := tampered("test run")) is not None:
        return out
    if gate.report is None:
        wb.discard_changes()
        return RedOutcome("failed", f"the test gate produced no readable report ({gate.reason})")
    return _RedRun(gate, gate.report, "full")


def run_red(wb: Workbench, task: Task, *, attempt: int, previous_failure: str | None = None) -> RedOutcome:
    """One red attempt, with the checks in SPEC order (L4-IMP-002): the protected-path revert (in `agent_step`), the
    stub guard, run (a) with its failure kinds, the criteria, the static gates (before the pre-satisfied confirmation
    when it has candidates, before the base run and before run (b), else after the red verdict: L4-IMP-096), the
    pre-satisfied confirmation, run (b); only then the commit."""
    base = wb.head()
    base_report = baseline(wb, base, task=task.key)
    static_baseline(wb, base)  # before the agent runs: the worktree is exactly the base
    run_setup(wb)
    stale = stale_for(wb, task, base_report)  # L4-OPS-015: the tests of the old text of a changed criterion
    # L4-IMP-082, L4-IMP-089: the existing tests the reviewed text lets red change in place
    listed = named_tests(wb, task, base, base_report)
    if listing := named_listing(listed):  # which existing tests the text named, before red runs (D4)
        wb.emit("named_tests.found", task=task.key, tests=list(listing), source=listed.source)
    for token, why in listed.kept:  # the names the text used that opened nothing: a person can see which and why
        wb.emit("named_tests.kept", task=task.key, token=token, reason=why)
    grant = red_grant(wb, task, base_report)  # L4-IMP-123: the own tests a person's answer lets red correct in place
    for g in grant.grants:  # `kept` is recorded even when nothing opens: it is the only place that says why
        wb.emit(
            "task.red_unfrozen", task=task.key, question=g.question, answer_sha256=g.digest, by=g.by,
            paths=list(g.paths), tests=list(g.ids), kept=[{"path": p, "why": why} for p, why in g.kept],
        )  # fmt: skip
    step = step_or_replay(wb, "red", task, attempt, previous_failure, stale=stale, named=listed, answer_edit=grant)
    if step.kind != "ok":
        wb.discard_changes()
        return _red_exit(step)
    assert step.result is not None
    result = step.result
    tdd = wb.cfg.tdd
    scope = enforce_red_scope(wb, task, base)
    guard = ProductionGuard(wb, base)  # test code run by the gates must not move production files after this point

    static: list[RedOutcome | None] = []  # the static gates' outcome, once per step (L4-IMP-096)

    def tampered(where: str) -> RedOutcome | None:
        notes = guard.check(where)
        if unsafe := stop_on_unsafe(wb):  # a planted link halts the unit (raised); a failed restore fails the attempt
            wb.discard_changes()
            return RedOutcome("failed", unsafe)
        if not notes:
            if (stuck := restore_replay(wb, where)) is not None:
                wb.discard_changes()
                return RedOutcome("failed", stuck)
            return None
        wb.discard_changes()
        return RedOutcome(
            "failed",
            "test code changed production files while a gate ran (a test may not write outside its own files): "
            + "; ".join(notes[:5]),
        )

    def refuse_tampering() -> RedOutcome | None:  # before a hold: the person is never shown a tampering step
        found = preexisting_test_changes(wb, task, base, stale, listed, grant)
        return _reject_preexisting(wb, found) if found else None

    def static_gates() -> RedOutcome | None:
        """Check 6, run once and before the step's first variant run, a held check or an accept (L4-IMP-096): the later
        calls give the same outcome."""
        if not static:
            # a lint error in a test file would be frozen and deadlock green
            worse = worse_static_gates(wb, base, "red")
            out = tampered("static gates")
            if out is None and worse:
                wb.discard_changes()
                out = RedOutcome("failed", worse)
            static.append(out)
        return static[0]

    run_setup(wb)  # an agent-edited environment must not decide the gate
    arm_replay_guard(wb)  # a replayed step commits exactly its saved patch
    changed = wb.changed_files()
    test_files = any(_matches(tdd.test_globs, p) or _matches(tdd.test_support_globs, p) for p in changed)
    reset = tree_before(wb)  # right before run 1, after the agent's edits: the tree a re-run starts from (L4-IMP-105)
    ran = _red_test_run(wb, task, attempt, base, base_report, reset, tampered, listed=listed, stale=stale, scope=scope)
    if isinstance(ran, RedOutcome):
        return ran
    gate, report = ran.gate, ran.report
    check_keys = ran.recorded(wb)  # task.red_ok's `check` and `files`: nothing for a `full` configuration (L4-IMP-120)
    head_s = gate.seconds if ran.check == "full" else 0.0  # a targeted run never bounds a whole-suite run
    criteria = wb.provider.criteria(wb.ref)
    family = {c.id for c in criteria}
    # the named tests red changed in place (L4-IMP-082, L4-IMP-089) and the own tests it changed under a person's
    # answer (L4-IMP-123), found once: the test files do not change below (the variant runs swap production files and
    # put them back byte for byte)
    in_place = _preexisting_changes(wb, task, base, stale) if listed.tests or grant.tests else []
    named_in_place = split_named(in_place, listed)[1] if listed.tests else []
    answer_in_place = split_answered(split_named(in_place, listed)[0], grant)[1] if grant.tests else []
    answer_ids = _answer_ids(answer_in_place, base_report, report)
    new_ids = new_test_ids(base_report, report) | {
        i for i in answer_ids if i in report.tests
    }  # D4: red tests of the step
    other_in_place = named_other_changed(wb, base, listed, base_report, report) if listed.other else []
    named = named_tracing(  # L4-IMP-093: which of them trace a cited criterion like a new test
        named_in_place, other_in_place, base_report, report, family, cap_universe(wb.provider, family),
        wb.cfg.verifier.max_criteria_per_test,
    )  # fmt: skip
    counted = named.counted
    # L4-IMP-093: the criteria the verifier would accept pass-to-pass, from the archived specs at the unit base; they
    # need no new test in any task, and a passing new test of one is confirmed by the base specs without a run
    changed_named = {  # the report ids of the named tests red changed in place: no evidence of the base any more
        test for test in report.tests
        if test in other_in_place or test in answer_ids
        or any(names_test_id(test, t.path, t.name) for t in named_in_place)
    }  # fmt: skip
    on_base = unchanged_on_base(wb, criteria, base_report, report, changed_named) if family else {}
    exempt = unchanged_criteria(wb, task, base_report) | set(on_base)
    # the judge reads no fix unit's events (L4-VER-018): a fix unit's task is never confirmed by the base specs alone
    spec_confirmed = {} if wb.event_context.get("fix_unit") else on_base
    aliases = cited_criteria(wb.provider, wb.ref, task.links)  # L4-KSP-012: the leaf's own cited criteria
    required = {c for c in aliases if c not in exempt}
    proved_earlier: dict[str, EarlierRed] = {}
    existing: dict[str, tuple[str, ...]] = {}
    tracing: dict[str, tuple[str, ...]] = {}
    pre_satisfied: dict[str, tuple[str, ...]] = {}
    confirmation = PreSatisfied()
    based = BaseRunResult()
    earlier: dict[str, EarlierRed] = {}
    by_spec: dict[str, tuple[str, ...]] = {}  # criteria the base specs confirmed, without a run (L4-IMP-093)
    overridden: dict[str, Override] = {}  # criteria a person's `accept` carried (design D8)
    overridden_tests: dict[str, tuple[str, ...]] = {}

    def refused_note(reason: str) -> str:
        """L4-IMP-093: a failure that says a cited criterion has no new test also names the changed named tests that
        trace it and do not count, and why, so that the next attempt fixes the test and writes no copy of it."""
        if not named.refused or not (reason.startswith("no new test traces ") or reason == NAMED_NOT_NEW):
            return reason
        cited_now = (set(result.criteria_ids) | required) or family
        notes = []
        for test, why in named.refused.items():
            if mine := sorted(trace_ids(report.tests[test]) & cited_now):
                notes.append(f"; {test}, which the task names, does not count for {', '.join(mine)}: {why}")
        return reason + "".join(notes)

    if family and (new_ids or counted) and not set(report.collection_errors) - set(base_report.collection_errors):
        # owner decision 4: a cited criterion that an earlier red of the unit proved, and whose tests pass now, needs
        # no copy among the new tests
        traced_new = set().union(*(trace_ids(report.tests[i]) for i in new_ids), *map(trace_ids, counted.values()))
        passing_now = {
            i: trace_ids(case) for i, case in report.tests.items() if i not in new_ids and case.status == "passed"
        }
        existing = {c: tuple(sorted(i for i, ids in passing_now.items() if c in ids)) for c in required - traced_new}
        proved_earlier = confirmed_by_earlier_red(wb, {c: t for c, t in existing.items() if t}, report, new_ids)
        check = check_criteria(
            result,
            family,
            {i: report.tests[i] for i in new_ids},
            trace_hint=trace_rules(wb.cfg.gates.test.command).hint,
            exempt=exempt | set(proved_earlier),  # M2: an honest step may list a criterion an earlier red proved
            required=required - set(proved_earlier),
            aliases=aliases,
            links=", ".join(task.links),
            named=counted,
        )
        for test in check.untraced:
            wb.emit("test.untraced", task=task.key, test=test)
        if check.error:
            wb.discard_changes()
            return RedOutcome("failed", refused_note(check.error))
        if over := over_cap_text(
            {i: report.tests[i] for i in new_ids},
            cap_universe(wb.provider, family),
            wb.cfg.verifier.max_criteria_per_test,
        ):  # L4-VER-052: before any variant run
            wb.discard_changes()
            return RedOutcome("failed", over)
        tracing = check.tracing
        passing = {c: t for c, t in tracing.items() if all(report.tests[i].status == "passed" for i in t)}
        earlier = {**proved_earlier, **confirmed_by_earlier_red(wb, passing, report, new_ids)}  # L4-IMP-003
        by_spec = {c: t for c, t in passing.items() if c in spec_confirmed and c not in earlier}  # L4-IMP-093
        candidates = {c: t for c, t in passing.items() if c not in earlier and c not in by_spec}
        if candidates and (out := static_gates()) is not None:  # L4-IMP-096: before the zero-value run and the base run
            return out
        confirmation = confirm_pre_satisfied(wb, candidates, real=report)
        for criterion in proved_earlier:  # proved by tests that exist already: recorded like the no-new-test path
            wb.emit(
                "criterion.pre_satisfied", task=task.key, criterion=criterion, tests=list(existing[criterion]), via=VIA
            )
        if (out := tampered("pre-satisfied confirmation")) is not None:
            return out
        left = {c: passing[c] for c in (*confirmation.unconfirmed, *confirmation.inconclusive)}
        if left:  # whatever the zero-value run left (all of it, or part): last, the base run, which only confirms
            if (out := static_gates()) is not None:  # L4-IMP-096: already known here; kept so an edit keeps the order
                return out
            based = confirmed_by_base_run(wb, left, new_ids, real=report, head_seconds=head_s)
            if (out := tampered("base run")) is not None:
                return out
        out, overridden = _decide_pre_satisfied(wb, task, passing, confirmation, based, result, refuse_tampering)
        if out is not None:
            return out
        overridden_tests = {c: tuple(passing[c]) for c in overridden}
        _accept(wb, task, "pre_satisfied", overridden)
        pre_satisfied = passing
        for criterion, tests in pre_satisfied.items():
            wb.emit("criterion.pre_satisfied", task=task.key, criterion=criterion, tests=list(tests),
                    **_via(criterion, earlier, based, confirmation, overridden, by_spec))  # fmt: skip
    # a stale test that is gone or fails now was replaced on purpose; one that still passes is simply kept
    replaced = frozenset(
        t for t in (stale.tests if stale else ()) if t not in report.tests or report.tests[t].status != "passed"
    )

    named_changed: list[Tampered] = []  # the named tests this red step changed in place, once the attempt is judged
    other_changed: list[str] = []  # the named tests of another language it changed in place (L4-IMP-089)

    def record_superseded() -> None:
        if replaced and stale:
            wb.emit(
                "tests.superseded", task=task.key, tests=sorted(replaced),
                criteria=sorted({c for t in replaced for c in stale.tests[t]}), reason="stale",
            )  # fmt: skip
        if named_changed:
            wb.emit(
                "tests.superseded", task=task.key, tests=sorted({test_id(t.path, t.name) for t in named_changed}),
                criteria=[], reason="named_by_task", source=listed.source, language="python",
            )  # fmt: skip
        claimed: set[tuple[str, str]] = set()
        for g in grant.opened:  # one record per question, each corrected test under the first answer that grants it
            mine = [t for t in answer_in_place if (t.path, t.name) in set(g.tests) and (t.path, t.name) not in claimed]
            claimed |= {(t.path, t.name) for t in mine}
            ids = _answer_ids(mine, base_report, report)
            if mine:
                wb.emit(
                    "tests.superseded", task=task.key, tests=sorted(i for i in ids if i in report.tests), criteria=[],
                    reason="answer", question=g.question, answer_sha256=g.digest, base=base,
                    vanished=sorted(i for i in ids if i in base_report.tests and i not in report.tests),
                    language="python",
                )  # fmt: skip
        changed_other = [(language_of(path), test) for path, test in listed.other if test in other_changed]
        for language in sorted({language for language, _ in changed_other}):
            wb.emit(
                "tests.superseded", task=task.key, tests=sorted(t for lang, t in changed_other if lang == language),
                criteria=[], reason="named_by_task", source=listed.source, language=language,
            )  # fmt: skip

    def proof_of(criterion: str, tests: Sequence[str]) -> dict[str, Any]:
        """`tests` trace the criterion; `discriminating` are the ones the zero-value run showed to look at the answer.
        A criterion confirmed by an earlier red names that red's tests (`discriminating`), `via` and the newest red's
        commit and task; `tests` stay this step's own, which `classify_red` allows to pass."""
        if criterion in overridden:
            return {
                "tests": list(tests), "proof": PROOF_PRE_SATISFIED, "discriminating": list(overridden_tests[criterion]),
                "via": override_via(overridden[criterion]), "question": overridden[criterion].question,
                "answer_sha256": overridden[criterion].answer_sha256, **override_who(overridden[criterion]),
            }  # fmt: skip
        if criterion in by_spec:  # no discriminating test: the verifier counts its passing tests pass-to-pass
            return {
                "tests": list(tests), "proof": PROOF_PRE_SATISFIED, "discriminating": [], "via": VIA_UNCHANGED_SPEC,
                "base_tests": list(on_base[criterion]),
            }  # fmt: skip
        return {
            "tests": list(tests),
            "proof": PROOF_PRE_SATISFIED,
            "discriminating": list(
                earlier[criterion].tests
                if criterion in earlier
                else confirmation.confirmed[criterion]
                if criterion in confirmation.confirmed
                else based.confirmed[criterion]
                if criterion in based.confirmed
                else confirmation.not_applicable[criterion]
            ),
            **(
                {"via": VIA, "red_sha": earlier[criterion].red_sha, "red_task": earlier[criterion].red_task}
                if criterion in earlier
                else {}
                if criterion in confirmation.confirmed
                else {"via": BASE_VIA, "base_sha": based.base_sha}
                if criterion in based.confirmed
                else {"via": VIA_NOT_APPLICABLE}
            ),
        }

    def finish_already_satisfied(proofs: dict[str, dict[str, Any]]) -> RedOutcome:
        """The commit of a task whose every cited criterion is pre-satisfied: the stubs go back to the base, the task
        is ticked, the proof travels inside the commit, no green step follows (L4-IMP-003)."""
        new_tests = frozenset(new_ids)
        notes = result.notes_for_verifier  # the schema caps it at 2000 characters
        for path in scope.stub_files:
            restore_to_base(wb, base, path)  # a stub no test needs is not left behind
        guard.release(scope.stub_files)
        release_replay(wb, scope.stub_files)
        if scope.stub_files:  # a test may import a stub symbol it never calls: the restored head must still run
            final = wb.run_gate("test-restored", wb.cfg.gates.test.command, reports=wb.cfg.gates.test.reports)
            if (out := tampered("restored test run")) is not None:
                return out
            final_report = final.report
            if (
                final_report is None
                or final_report.collection_errors
                or any((c := final_report.tests.get(i)) is None or c.status != "passed" for i in new_ids)
            ):
                wb.discard_changes()
                return RedOutcome(
                    "failed",
                    "the new tests do not pass without the stubs you added: they import a name only a stub "
                    "defines (remove the unused import), or the stub is needed and the criterion is not "
                    "already satisfied",
                )
        browser = task_browser_tests(wb, base, None) if e2e_configured(wb.cfg) else ()  # L4-IMP-101: no green follows
        if browser := _runnable_browser_tests(wb, task, "red", browser, report.tests):
            why, shown = _task_e2e_reason(wb, task, base, browser, freeze_phase=None, phase="red")
            if (out := tampered("e2e run")) is not None:
                return out
            if why:
                wb.discard_changes()
                return RedOutcome("failed", why, excerpt=shown)
        if (out := tampered("before the already-satisfied commit")) is not None:
            return out
        if linked := outside_links_reason(wb, base, "red"):
            wb.discard_changes()
            return RedOutcome("failed", linked)
        wb.provider.set_marker(wb.ref, task.key, Marker.DONE)
        parents = tick_completed_parents(wb.provider, wb.ref)
        # contract C22, as for red and green: the proof travels inside the commit and names the base; the sha follows
        wb.restore_ledger()
        record_superseded()
        wb.emit(
            "task.red_ok", task=task.key, base=base, tests=sorted(new_tests), frozen=[], notes=notes,
            criteria=proofs, suppressions=_suppressions(result), tdd="already-satisfied",
            **check_keys, **recorded_entries(wb, task, result.unasserted),
        )  # fmt: skip
        wb.emit(
            "task.done", task=task.key, base=base, parents=parents, notes=notes, tdd="already-satisfied",
            suppressions=_suppressions(result),
        )  # fmt: skip
        sha = wb.commit(
            _red_commit_message(wb, task, already_satisfied=True),
            task=task.key, attempt=attempt, phase="red", tdd="already-satisfied",
        )  # fmt: skip
        wb.emit("task.red_committed", task=task.key, base=base, sha=sha)
        wb.emit("task.green_committed", task=task.key, base=base, sha=sha)
        wb.push()
        return RedOutcome(
            "already_satisfied", sha=sha, new_ids=new_tests, base_report=base_report, criteria=proofs,
            superseded=replaced, check=ran.check,
        )  # fmt: skip

    reported = tuple(sorted(set(result.criteria_ids)))
    cited = tuple(sorted(set(reported) | required))  # L4-KSP-013: the leaf's cited criteria are proved too
    reason = result.tdd_exemption.reason.strip() if result.tdd_exemption else ""
    if (  # L4-IMP-003: no new test, no file changed, and the task says that tests of an earlier task already hold it
        reported and reason.startswith(ALREADY_SATISFIED) and not new_ids and not test_files and not scope.stub_files
        and not [p for p in changed if p != wb.ledger_rel]
        and not set(report.collection_errors) - set(base_report.collection_errors)
    ):  # fmt: skip
        if unknown := [c for c in cited if c not in family]:
            wb.discard_changes()
            return RedOutcome("failed", f"criteria that are not one of this unit's: {', '.join(unknown)}")
        candidates = {
            c: tuple(sorted(i for i, case in report.tests.items() if case.status == "passed" and c in trace_ids(case)))
            for c in cited
        }
        if bare := [c for c, tests in candidates.items() if not tests]:
            wb.discard_changes()
            return RedOutcome("failed", f"no test traces {', '.join(bare)} yet: write a new test for each")
        earlier = confirmed_by_earlier_red(wb, candidates, report, frozenset())
        by_spec = {c: t for c, t in candidates.items() if c in spec_confirmed and c not in earlier}  # L4-IMP-093
        confirmation = confirm_pre_satisfied(
            wb, {c: t for c, t in candidates.items() if c not in earlier and c not in by_spec}, real=report
        )
        if (out := tampered("pre-satisfied confirmation")) is not None:
            return out
        left = {c: candidates[c] for c in (*confirmation.unconfirmed, *confirmation.inconclusive)}
        if left:
            every = {t for tests in candidates.values() for t in tests}
            based = confirmed_by_base_run(wb, left, every, real=report, head_seconds=head_s)
            if (out := tampered("base run")) is not None:
                return out
        out, overridden = _decide_pre_satisfied(wb, task, candidates, confirmation, based, result, refuse_tampering)
        if out is not None:
            return out
        overridden_tests = {c: tuple(candidates[c]) for c in overridden}
        _accept(wb, task, "pre_satisfied", overridden)
        for criterion, tests in candidates.items():
            wb.emit("criterion.pre_satisfied", task=task.key, criterion=criterion, tests=list(tests),
                    **_via(criterion, earlier, based, confirmation, overridden, by_spec))  # fmt: skip
        return finish_already_satisfied({c: proof_of(c, candidates[c] if c in by_spec else ()) for c in candidates})
    allowed = {t for tests in pre_satisfied.values() for t in tests}
    # only a counted named test that traces a CITED criterion is a red test of this step (L4-IMP-093, SCN-IMP-440)
    named_proofs = tuple(sorted({t for tests in tracing.values() for t in tests if t in counted}))
    still_rejected = preexisting_test_changes(wb, task, base, stale, listed, grant)
    other_unchanged = [  # named, failing and not changed by red: the verdict says what to do (D3)
        t for t in listed.other_ids() if t not in other_in_place and t in report.tests
        and report.tests[t].status in ("failed", "error")
    ]  # fmt: skip
    if broken := [t for t in still_rejected if (t.path, t.name) in {*listed.tests, *grant.tests}]:
        return _reject_preexisting(wb, broken)  # a named or granted test is changed in place, never removed: first

    def judge(judged: TestReport) -> RedVerdict:
        return classify_red(
            base_report, judged, test_files_changed=test_files,
            failure_kinds=True, allowed_passing=allowed, excerpt=excerpter(wb),
            rules=trace_rules(wb.cfg.gates.test.command), superseded=stale.tests if stale else (),
            named_changed=[(t.path, t.name) for t in named_in_place], named_other=other_in_place,
            named_unchanged=other_unchanged, named_proofs=named_proofs, answer_edited=answer_ids,
        )  # fmt: skip

    verdict = judge(report)
    if not verdict.ok and verdict.regressed:  # L4-IMP-105: the regression is the attempt's only reason
        again = recheck_step(
            wb, task=task.key, phase="red", attempt=attempt, run_1=gate, regressed=verdict.regressed,
            red_tests=new_ids, reset=reset, extra_env=None, guard=lambda: tampered("test re-run"),
        )  # fmt: skip
        if again is not None:
            if again.guard is not None:
                return again.guard
            if again.report is not None:  # every regressed test passed on the re-run: judged again on the merged report
                report = again.report
                verdict = judge(report)
            else:
                verdict = replace(verdict, reason=verdict.reason + again.suffix)
    if not verdict.ok:
        wb.discard_changes()
        return RedOutcome("failed", refused_note(verdict.reason), excerpt=verdict.excerpt)
    if still_rejected:  # after classify_red: it keeps its reasons
        return _reject_preexisting(wb, still_rejected)
    named_changed[:] = named_in_place
    other_changed[:] = other_in_place
    proofs = {criterion: proof_of(criterion, tests) for criterion, tests in pre_satisfied.items()}
    proofs.update({criterion: proof_of(criterion, ()) for criterion in proved_earlier})
    open_criteria = {c: t for c, t in tracing.items() if c not in pre_satisfied}
    discriminating: Mapping[str, Sequence[str]] = {}
    run_b_overrides: dict[str, Override] = {}  # run (b) criteria a person's `accept` carried
    zeroed = list(scope.stub_files)
    if open_criteria:  # L4-IMP-084: the stubs that HEAD holds (an earlier task's) answer run (b) with red's own
        head_stubs = head_stub_modules(wb, sorted({t for tests in open_criteria.values() for t in tests}))
        zeroed = sorted({*zeroed, *head_stubs})
    if open_criteria and zeroed:
        if (out := static_gates()) is not None:  # L4-IMP-096: before run (b)
            return out
        vacuity = vacuity_check(wb, zeroed, open_criteria, real=report)
        if (out := tampered("vacuity check")) is not None:
            return out
        if vacuity.reason or vacuity.vacuous:  # the agent's: the message lists the inconclusive ones apart
            wb.discard_changes()
            return RedOutcome("failed", vacuity.message)
        if vacuity.inconclusive:
            overrides = {
                c: o
                for c, o in accepted_overrides(wb, task.key, "vacuity").items()
                if c in open_criteria and o.covers(open_criteria[c])
            }
            open_ = sorted(c for c in vacuity.inconclusive if c not in overrides)
            if open_:
                held = HeldCheck(
                    task.key, "red", "vacuity", tuple(open_),
                    tuple(sorted({t for c in open_ for t in open_criteria[c]})), vacuity.inconclusive[open_[0]],
                    ("test-zero",),
                )  # fmt: skip
                held = capture(wb, held, result)  # before the discard: an accept replays this step (L4-IMP-065)
                wb.discard_changes()
                return RedOutcome("held", held=held)
            run_b_overrides = {c: overrides[c] for c in vacuity.inconclusive}
            _accept(wb, task, "vacuity", run_b_overrides)
        discriminating = vacuity.proofs
    elif open_criteria and (message := no_assertion_failure(report, open_criteria)):
        wb.discard_changes()
        return RedOutcome("failed", message)
    for criterion, tests in open_criteria.items():
        failing = [t for t in tests if fails_on_zero(report.tests.get(t))]
        proofs[criterion] = {
            "tests": list(tests),
            "proof": PROOF_ZERO_VALUE if zeroed else PROOF_RED_ASSERTION,
            "discriminating": list(discriminating.get(criterion) or failing),
        }
        if criterion in run_b_overrides:  # counted on the evidence of the real run (run (b) could not decide)
            proofs[criterion] |= {
                "discriminating": list(tests), "via": override_via(run_b_overrides[criterion]),
                "question": run_b_overrides[criterion].question,
                "answer_sha256": run_b_overrides[criterion].answer_sha256,
                **override_who(run_b_overrides[criterion]),
            }  # fmt: skip
    if (out := static_gates()) is not None:  # once per step: a step that made a variant run has its outcome already
        return out
    new_tests = frozenset(new_ids)
    notes = result.notes_for_verifier  # the schema caps it at 2000 characters
    if tracing and not open_criteria and not (named_changed or other_changed or answer_in_place):
        # every cited criterion is pre-satisfied: the harness has proved it (L4-IMP-003). A named test that red
        # changed fails now and only green makes it pass, so the task is no already-satisfied one (L4-IMP-089)
        return finish_already_satisfied(proofs)
    if (out := tampered("before the red commit")) is not None:
        return out
    if linked := outside_links_reason(wb, base, "red"):
        wb.discard_changes()
        return RedOutcome("failed", linked)
    # The proof is recorded BEFORE the commit so that it travels inside it: a run killed right after the push has
    # nothing else on the branch to resume from (the ledger tail after a commit is only ever a local file).
    # The event names the step base instead of the red sha, which does not exist yet.
    wb.restore_ledger()
    wb.git.run("add", "-A", config=wb.exclude_config)
    tree = wb.git.run("write-tree").stdout.strip()
    frozen = build_manifest(wb.git, tree, base, test_globs=tdd.test_globs, support_globs=tdd.test_support_globs)
    record_superseded()
    wb.emit(
        "task.red_ok", task=task.key, base=base, tests=sorted(new_tests), frozen=sorted(frozen.files), notes=notes,
        criteria=proofs, suppressions=_suppressions(result), **check_keys,
        **recorded_entries(wb, task, result.unasserted),
    )  # fmt: skip
    sha = wb.commit(
        _red_commit_message(wb, task, already_satisfied=False), task=task.key, attempt=attempt, phase="red", tdd="red"
    )
    wb.emit("task.red_committed", task=task.key, base=base, sha=sha)  # contract C22: the sha, which the commit lacked
    manifest = replace(frozen, red_sha=sha)
    wb.push()
    needed = required_red(wb, task, new_tests, report)  # after the commit: its `task.red_committed` names the commit
    return RedOutcome(
        "ok", sha=sha, new_ids=new_tests, manifest=manifest, base_report=base_report, criteria=proofs,
        superseded=replaced, check=ran.check, files=ran.files, required=needed.ids, earlier=needed.earlier,
        dropped=needed.dropped,
    )  # fmt: skip


def _last_checkpoint(wb: Workbench) -> tuple[str, str, str] | None:
    """(commit, task, tdd) of this unit's newest commit that carries an `L4-TDD` trailer, looking past ledger
    commits."""
    fmt = "%H%x01" + "%x01".join(f"%(trailers:key=L4-{k},valueonly,separator=%x2c)" for k in ("Unit", "Task", "TDD"))
    log = wb.git.run("log", "--max-count=50", f"--format={fmt}%x02").stdout
    for record in filter(None, (r.strip("\n") for r in log.split("\x02"))):
        sha, unit, task, tdd = (part.strip() for part in record.split("\x01"))
        if tdd and unit == wb.ref.id:
            return sha, task, tdd
    return None


def _named_proofs_of(red_ok: Mapping[str, Any], new_ids: Collection[str]) -> set[str]:
    """The ids of the changed named tests that a `task.red_ok` record counted (L4-IMP-093): the tests of a criterion's
    proof that are no new test of the step and that the proof does not record as passing already."""
    criteria = red_ok.get("criteria")
    found: set[str] = set()
    for info in criteria.values() if isinstance(criteria, Mapping) else ():
        if not isinstance(info, Mapping) or info.get("proof") == PROOF_PRE_SATISFIED:
            continue
        found |= {fold_subtest_id(str(t)) for t in info.get("tests") or ()}
    return found - set(new_ids)


def _resume_base(
    wb: Workbench, sha: str, parent: str, data: Mapping[str, Any], targeted: bool
) -> tuple[GateResult, str]:
    """The gate run that measures a resumed red's base, and why a targeted red's files were not left out of it ("" when
    they were, or when the red was not targeted). A targeted red only adds test files, so the work tree without them
    is the red commit's parent: that run is the base a whole red measured (L4-IMP-119, L4-IMP-121). Fail safe: a record
    the commit does not match, or files that cannot be put back byte for byte, give today's rebuild (a whole run at the
    red commit) and a reason for `task.red_check_disabled`."""
    with wb.at_clean_head():
        run_setup(wb)
        why = ""
        if targeted:
            saved = _red_files_present(wb, sha, parent, data.get("files"))
            if saved is None:
                why = "resume_files"
            else:
                gate, exact = _run_without(wb, sha, saved)
                if exact:
                    return gate, ""
                why = "resume_put_back"
        return wb.run_gate("baseline", wb.cfg.gates.test.command, reports=wb.cfg.gates.test.reports), why


def _red_files_present(wb: Workbench, sha: str, parent: str, listed: Any) -> dict[str, tuple[bytes, int]] | None:
    """`path -> (content, mode)` of the files `listed` in a `task.red_ok` when the red commit added exactly those test
    files: each is a regular file of the work tree with the commit's own bytes, did not exist at the commit's parent,
    and no other path of the commit is anything but the unit's own folder or a tool cache. None otherwise."""
    if not isinstance(listed, list) or not listed or len(listed) > red_check.MAX_FILES:
        return None
    if not all(isinstance(f, str) and f and f == PurePosixPath(f).as_posix() for f in listed):
        return None
    if len(set(listed)) != len(listed) or any(f.startswith("/") or ".." in f.split("/") for f in listed):
        return None
    folders = (  # the unit's own folder and the one that holds the run's ledger (a fix unit's parent): harness files
        wb.ref.path.resolve().relative_to(wb.worktree.resolve()).as_posix(),
        Path(wb.ledger_rel).parents[2].as_posix(),
    )
    raw = wb.git.run_bytes("diff", "--name-only", "-z", "--no-renames", parent, sha, "--")
    changed = [p.decode("utf-8", "surrogateescape") for p in raw.split(b"\0") if p]
    if any(
        p not in listed and not p.startswith(tuple(f"{f}/" for f in folders)) and not is_tool_noise(p) for p in changed
    ):
        return None
    saved: dict[str, tuple[bytes, int]] = {}
    for path in listed:
        if wb.git.run("cat-file", "-e", f"{parent}:{path}", check=False).returncode == 0:
            return None  # the parent had it: the red commit changed a file, it did not add one
        blob = wb.git.run_bytes("cat-file", "blob", f"{sha}:{path}", check=False)
        try:
            held = read_inside(wb.worktree, path, limit=MAX_SNAPSHOT_BYTES)
        except (UnsafeFile, OSError):
            return None
        if held is None or held[0] != blob or not blob:
            return None
        saved[path] = held
    return saved


def _restore_missing(wb: Workbench, sha: str, listed: Any) -> None:
    """A run killed inside the files-absent run leaves the red's files removed, and `at_clean_head` sets that work in
    progress aside and back. Put each listed file that the red commit holds and the work tree lacks back from the red
    commit, so that green's freeze does not report them as tampering. Never touches a file that is present."""
    if not isinstance(listed, list):
        return
    for path in listed:
        if not isinstance(path, str) or not path or path.startswith("/") or ".." in path.split("/"):
            continue
        if (wb.worktree / path).exists() or (wb.worktree / path).is_symlink():
            continue
        if wb.git.run("cat-file", "-e", f"{sha}:{path}", check=False).returncode == 0:
            wb.git.run("checkout", sha, "--", f":(literal){path}")


def _write_file(root: Path, rel: str, data: bytes, mode: int) -> None:
    write_inside(root, rel, data, mode=mode)


def _run_without(wb: Workbench, sha: str, saved: Mapping[str, tuple[bytes, int]]) -> tuple[GateResult, bool]:
    """Run the baseline gate with `saved`'s files absent, then put each back with its bytes and mode. The second value
    is False when a file is not back exactly; git then restores them from the red commit, so that the caller's own
    run is on the red commit's tree."""
    try:
        for path in saved:
            unlink_inside(wb.worktree, path)
        gate = wb.run_gate("baseline", wb.cfg.gates.test.command, reports=wb.cfg.gates.test.reports)
    finally:
        exact = True
        for path, (data, mode) in saved.items():
            try:
                _write_file(wb.worktree, path, data, mode)
                held = read_inside(wb.worktree, path, limit=MAX_SNAPSHOT_BYTES)
                exact = exact and held is not None and held[0] == data and held[1] & 0o7777 == mode & 0o7777
            except (UnsafeFile, OSError):
                exact = False
        if not exact:
            wb.git.run("checkout", sha, "--", *(f":(literal){path}" for path in saved))
    return gate, exact


def required_red(
    wb: Workbench, task: Task, new_ids: Collection[str], report: TestReport,
    *, events: Sequence[LedgerEvent] | None = None,
) -> RequiredRed:  # fmt: skip
    """The ids green must pass for `task` (L4-IMP-124): the ids of the red step just run (`new_ids`, always required)
    and the ids of the earlier red steps of its window (`own_red.window`, folded by `own_red.red_ids`: less the stale,
    removed and vanished ids of `tests.superseded` records), less the ones that `report` lacks. `report` is the one run
    of the step's own red commit (run (a) of the step, or the run at the checkpoint of a resumed red): an earlier id
    that it does not hold is `dropped` only when a person's commit removed or changed its file since the red commit
    that recorded it (`own_red.removed_by_person`); an id that a harness step moved or deleted stays required, so that
    a step cannot release its own earlier test (green fails naming it). The ledger is read from the run's files when
    `events` is None."""
    events = _ledger_events(wb) if events is None else events
    new = frozenset(new_ids)
    steps = own_red.window(events, task.key, wb.event_context.get("fix_unit"), git=wb.git)
    ids: set[str] = set(new)
    earlier: dict[str, str] = {}
    dropped: list[str] = []
    commits: dict[int, str] = {}
    reads = own_red.Reads(wb.git)  # the trees and files that the drops read, once per call
    for test, event in own_red.red_sources(events, within=steps).items():
        if test in new:
            continue
        if id(event) not in commits:
            commits[id(event)] = own_red.red_sha(wb.git, events, event) or ""
        if (
            test not in report.tests
            and commits[id(event)]
            and own_red.removed_by_person(wb.git, commits[id(event)], test, reads=reads)
        ):
            dropped.append(test)
            continue
        ids.add(test)
        earlier[test] = commits[id(event)]
    return RequiredRed(frozenset(ids), earlier, tuple(sorted(dropped)))


def resume_red(wb: Workbench, task: Task) -> RedOutcome | None:
    """A run that died between the red commit and the green commit left the red checkpoint on the unit branch:
    redoing red there would fail ("no tests added"), so the task resumes at green. Needs the `task.red_ok` event of
    the earlier run for the new test ids: it is inside the red commit, so it survives any kill.
    M1: state-vcs-locks 1.22/1.23 (`step_key`, `reconcile`)."""
    last = _last_checkpoint(wb)
    if last is None or last[1:] != (task.key, "red"):
        return None
    sha = last[0]
    # a fix unit's events go to its parent's run ledger, which is where the earlier run wrote `task.red_ok`
    ledger_unit = wb.worktree / Path(wb.ledger_rel).parents[2]
    ledger = read_ledger(ledger_unit).events
    fix_unit = wb.event_context.get("fix_unit")
    base = wb.git.rev_parse(f"{sha}~1")
    event = next(
        (
            e for e in reversed(ledger)
            if e.type == "task.red_ok" and e.data.get("task") == task.key and e.data.get("base") == base
            and e.data.get("fix_unit") == fix_unit
        ),
        None,
    )  # fmt: skip
    if event is None:
        return None
    new_ids = frozenset(fold_subtest_id(str(i)) for i in event.data.get("tests", []))  # an older run: L4-GAT-006
    targeted = event.data.get("check") == "targeted"  # L4-IMP-120: a missing key is `full`
    gate, why = _resume_base(wb, sha, base, event.data, targeted)
    if targeted:
        _restore_missing(wb, sha, event.data.get("files"))
    if why and not red_check.unit_switched(ledger):  # L4-IMP-121: fail safe, once for the unit
        wb.emit("task.red_check_disabled", task=task.key, attempt=0, why=why, tests=[], red_sha=sha)
    if gate.report is None or gate.report.collection_errors:
        raise BaselineFailed(f"the test gate cannot run at the red checkpoint: {gate.reason or 'collection errors'}")
    # L4-IMP-124: the same ids as after an unbroken red; the earlier red tests are red tests and no member of the base
    needed = required_red(wb, task, new_ids, gate.report, events=ledger)
    base = TestReport({i: c for i, c in gate.report.tests.items() if i not in needed.ids})
    # a named test red changed in place counts for its criterion (L4-IMP-093): it passed at the real base and fails at
    # this head, so the rebuilt base holds it as passing, and green must make it pass again as after an unbroken red
    for test in _named_proofs_of(event.data, new_ids):
        if (case := base.tests.get(test)) is not None and case.status != "passed":
            base.tests[test] = replace(case, status="passed", message="", failure_kind=None, detail="", when="")
    tdd = wb.cfg.tdd
    manifest = build_manifest(wb.git, sha, f"{sha}~1", test_globs=tdd.test_globs, support_globs=tdd.test_support_globs)
    wb.emit("task.red_resumed", task=task.key, sha=sha)
    files = tuple(str(f) for f in event.data.get("files") or ()) if targeted else ()
    return RedOutcome(
        "ok", sha=sha, new_ids=new_ids, manifest=manifest, base_report=base, check="targeted" if targeted else "full",
        files=files, required=needed.ids, earlier=needed.earlier, dropped=needed.dropped,
    )  # fmt: skip


def _red_exit(step: StepOutcome) -> RedOutcome:
    if step.kind == "held":
        assert step.held is not None
        return RedOutcome("held", held=step.held)
    if step.kind == "blocked":
        assert step.result is not None
        return RedOutcome(
            "blocked", questions=step.result.questions, summary=step.blocked_summary, clauses=step.clauses
        )
    return RedOutcome("failed", step.reason, excerpt=step.excerpt)


def fix_gate_env(wb: Workbench) -> dict[str, str] | None:
    """The environment of the test gate in the green step of a fix unit's task (L4-OPS-012, D12): the verifier's
    coverage plugin, so that a failure only the measurement causes reaches the fixer as an ordinary failed gate, with
    its log. Its output goes to a private folder of the step (`.l4-out/fix-cov`, the one place the gate sandbox can
    write) and is never read: only the gate's pass or fail is used. None for any other unit, for a gate that does not
    run Python, and when `.l4-out/fix-cov` is a symlink (repository content: nothing is written through it)."""
    if read_fix_marker(wb.ref.path) is None or not is_python_gate(wb.cfg.gates.test.command):
        return None
    try:
        reject_symlinks(wb.worktree, ".l4-out", "fix-cov")
    except UnsafeFile as exc:
        log.warning("%s: the fix gate runs without coverage: %s", wb.ref.id, exc)
        return None
    unit = wb.ref.path.resolve().relative_to(wb.worktree.resolve()).as_posix()
    roots = wb.cfg.verifier.evidence.module_roots
    packages = set()
    for path in {*wb.branch_changed_files(), *wb.changed_files()}:
        parts = path.split("/")
        if path.endswith(".py") and ".." not in parts and file_kind(path, unit, wb.cfg) == "code":
            packages.add("/".join(parts[:2]) if parts[0] in roots and len(parts) > 2 else parts[0])
    out = wb.worktree / ".l4-out" / "fix-cov"
    shutil.rmtree(out, ignore_errors=True)
    try:
        return cov_env(out, sorted(packages))
    except (ValueError, OSError) as exc:  # an unsafe path name: the gate runs as before
        log.warning("%s: the fix gate runs without coverage: %s", wb.ref.id, exc)
        return None


MAX_EARLIER_LISTED = 50


def _record_earlier_red(wb: Workbench, task: Task, red: RedOutcome, attempt: int) -> None:
    """L4-IMP-124: `task.earlier_red` once per green attempt that requires an id of an earlier red step or dropped one,
    and, once per dropped id, `tests.superseded{reason: "removed"}`, so that the verifier does not expect a test that no
    longer exists (the ids of every `task.red_ok` are `must_contain` of step 3's test gate). The outcome is reused by
    the next attempt of the task: its records are written once."""
    if not red.earlier and not red.dropped:
        return
    wb.emit(
        "task.earlier_red", task=task.key, attempt=attempt, tests=sorted(red.earlier)[:MAX_EARLIER_LISTED],
        dropped=[{"id": test, "why": "no longer exists"} for test in red.dropped],
    )  # fmt: skip
    if not red.dropped_recorded:
        for test in red.dropped:
            wb.emit("tests.superseded", task=task.key, tests=[test], criteria=[], reason="removed")
        red.dropped_recorded = True


def run_green(
    wb: Workbench, task: Task, red: RedOutcome, *, attempt: int, previous_failure: str | None = None,
    carry: NearPass | None = None,
) -> GreenOutcome:  # fmt: skip
    assert red.manifest is not None and red.base_report is not None
    base = wb.head()
    run_setup(wb)
    static_baseline(wb, base)
    _record_earlier_red(wb, task, red, attempt)
    human, named, source = _unfreeze_parts(wb, task, red.manifest)
    unfreeze = _combine(human, named)
    manifest = red.manifest
    if unfreeze.paths:  # these frozen files are named by a human answer or by the task's own text: the task's to change
        manifest = replace(manifest, files={p: f for p, f in manifest.files.items() if p not in unfreeze.paths})
    for actor in ("human", "agent"):  # an agent's unfreeze is never recorded as a person's (L4-QMD-009, review 2 N2)
        people = Unfreeze(
            tuple(g for g in human.grants if g.reason == "human_answer" and g.by == actor),
            human.kept if actor == "human" else (),
        )
        if people.paths:
            wb.emit(
                "task.unfrozen", task=task.key, paths=list(people.paths), reason="human_answer", by=actor,
                question=people.question, answer_sha256=people.answer_sha256, red_sha=red.manifest.red_sha,
                kept=[{"path": p, "why": why} for p, why in people.kept],
            )  # fmt: skip
    for grant in (g for g in human.grants if g.reason == "delegate_answer"):  # L4-DLG-014: its own label
        wb.emit(
            "task.unfrozen", task=task.key, paths=list(grant.paths), reason="delegate_answer", question=grant.question,
            answer_sha256=grant.answer_sha256, by="delegate", profile=grant.profile, model=grant.model,
            red_sha=red.manifest.red_sha,
        )  # fmt: skip
    if named.paths or named.kept:  # `kept` is recorded even when nothing opens: it is the only place that says why
        wb.emit(
            "task.unfrozen", task=task.key, paths=list(named.paths), reason="named_by_task", source=source,
            red_sha=red.manifest.red_sha, kept=[{"path": p, "why": why} for p, why in named.kept],
        )  # fmt: skip
    # L4-IMP-101: the red commit's own browser tests, read from git so that a resumed red counts the same
    browser = task_browser_tests(wb, f"{red.manifest.red_sha}^", red.manifest.red_sha) if e2e_configured(wb.cfg) else ()
    browser = _runnable_browser_tests(wb, task, "green", browser, [*red.base_report.tests, *red.required])
    step = step_or_replay(
        wb, "green", task, attempt, previous_failure, unfreeze, carry=carry,
        browser_tests=[f"{path}::{name}" for path, name in browser],
    )  # fmt: skip
    if step.kind != "ok":
        wb.discard_changes()  # back to the red commit: it stays, the work of this attempt does not
        if step.kind == "held":
            assert step.held is not None
            return GreenOutcome("held", held=step.held)
        if step.kind == "blocked":
            assert step.result is not None
            return GreenOutcome(
                "blocked", questions=step.result.questions, summary=step.blocked_summary, clauses=step.clauses
            )
        return GreenOutcome("failed", step.reason, excerpt=step.excerpt)
    _check_opened(wb, red, unfreeze, red.manifest)
    put_back = restore_frozen(wb.git, manifest, events=wb, excludes=wb.excludes)
    put_back += freeze_test_paths(wb, task, base, keep=unfreeze.paths, phase="green")
    release_replay(wb, put_back)  # a replayed step keeps what the freeze put back: the patch's version is not expected
    run_setup(wb)  # gates.setup runs on an environment the harness rebuilt after the agent step (L4-SEC-036)
    arm_replay_guard(wb)  # a replayed step commits exactly its saved patch
    extra_env = fix_gate_env(wb)
    mark = wb.mark_tested() if extra_env is None else None  # the tree the gate tests: taken before it can write (D1)
    reset = tree_before(wb)  # right before run 1: the tree a re-run starts from (L4-IMP-105)
    gate = wb.run_gate("test", wb.cfg.gates.test.command, reports=wb.cfg.gates.test.reports, extra_env=extra_env)
    stuck = restore_replay(wb, "test run")
    why = green_failures(red.base_report, sorted(red.required), gate, red.superseded, red.earlier)
    suffix = ""
    if why[0] and why.regressed:  # the regression is the attempt's only reason
        again = recheck_step(
            wb, task=task.key, phase="green", attempt=attempt, run_1=gate, regressed=why.regressed,
            red_tests=red.required, reset=reset, extra_env=extra_env, guard=lambda: restore_replay(wb, "test re-run"),
        )  # fmt: skip
        if again is not None:
            stuck = stuck or again.guard
            suffix = again.suffix
            if again.report is not None:  # judged again on the merged report: a later reason still fails the attempt
                gate = replace(gate, report=again.report)
                why = green_failures(red.base_report, sorted(red.required), gate, red.superseded, red.earlier)
    reason, named = why
    if reason:
        reason += suffix  # `; failed again on a re-run (...)` or `; its re-run was not usable`, or nothing
        reason += _targeted_red_effect(wb, task, red, attempt, why, gate)  # L4-IMP-121, L4-IMP-122
    hung = gate_hung(gate) if reason else []
    excerpt = excerpter(wb)(gate.report, named) if reason and named and gate.report is not None else ""
    if hung:
        excerpt = hang_excerpt(hung) or excerpt
        wb.emit("gate.hung", task=task.key, tests=[h.id for h in hung], attempt=attempt)
    held: HeldCheck | None = None
    static = ""  # the reason when only a static gate failed: a near pass, unless something below says otherwise
    if not reason:
        reason = static = worse_static_gates(wb, base, "green")  # L4-IMP-096: before the test-at-red run, any accept
        stuck = stuck or restore_replay(wb, "static gates")  # a linter that writes files: before the test-at-red run
    if not reason and not stuck:  # no test-at-red run, hold or accept on a tree the replay could not put back
        reason, held = _undiscriminating(wb, red, unfreeze, gate.report, task)
    stuck = stuck or restore_replay(wb, "test-at-red run")
    if held is not None and (unsafe := stop_on_unsafe(wb)):  # a planted link or a failed restore wins over a hold
        held, reason = None, unsafe
    if held is not None:  # the test-at-red run could not decide: held, or counted on a person's `accept`
        overrides = accepted_overrides(wb, task.key, "at_red")
        open_ = sorted(t for t in held.tests if t not in overrides)
        if open_:
            assert step.result is not None
            kept = capture(wb, held.only(open_), step.result)  # before the discard: an accept replays this step
            wb.discard_changes()  # back to the red commit, which stays; the attempt is not counted
            return GreenOutcome("held", held=kept)
        _accept(wb, task, "at_red", {t: overrides[t] for t in held.tests}, key="tests")
    if not reason and not stuck and browser and gate.report is not None:  # the unit report may show a shared directory
        browser = _runnable_browser_tests(wb, task, "green", browser, gate.report.tests)
    if not reason and not stuck and browser:  # last: a task that fails any other check pays for no build or e2e run
        reason, excerpt = _task_e2e_reason(wb, task, base, browser, keep=unfreeze.paths, freeze_phase="green")
        stuck = stuck or restore_replay(wb, "e2e run")
    reason = reason or stuck or restore_replay(wb, "before the green commit")
    reason = stop_on_unsafe(wb) or reason or outside_links_reason(wb, base, "green")
    if reason:
        near = None
        try:
            # L4-IMP-100: every test passed and only a static gate is worse: the next attempt starts from this one
            alone = static and reason == static and not stuck and wb.replay_question is None
            if alone and not outside_links_reason(wb, base, "green"):
                near = _near_pass(wb, task, attempt, static)
        except GitError as exc:  # the patch could not be taken: no near pass, and the changes go as ever
            log.warning("%s: no near pass for task %s attempt %d: %s", wb.ref.id, task.key, attempt, exc)
        finally:
            wb.discard_changes()
        return GreenOutcome("failed", reason, excerpt=excerpt, hung=tuple(hung), near_pass=near)
    wb.provider.set_marker(wb.ref, task.key, Marker.DONE)
    parents = tick_completed_parents(wb.provider, wb.ref)
    assert step.result is not None
    # before the commit, like `task.red_ok`: the commit carries it, so a kill after it cannot lose the record
    wb.emit(
        "task.done", task=task.key, base=base, parents=parents, notes=step.result.notes_for_verifier,
        suppressions=_suppressions(step.result), **recorded_entries(wb, task, step.result.unasserted),
    )  # fmt: skip
    sha = wb.commit(
        f"feat({wb.ref.name}): {task.title} [skip ci]", task=task.key, attempt=attempt, phase="green", tdd="green"
    )
    wb.keep_tested(mark, gate.report, sha)  # L4-IMP-088: the next task's baseline may reuse this run
    wb.emit("task.green_committed", task=task.key, base=base, sha=sha)  # contract C22
    wb.push()
    return GreenOutcome("ok", sha=sha)


REGRESSED_AFTER_TARGETED = (
    "; the red step of this task ran only its new test files (L4-IMP-122): if no change of the code can make these "
    "tests pass, report status blocked with a question that names the test file"
)
MISSING_AFTER_TARGETED = (
    "; the red step of this task ran only its new test files (L4-IMP-122): the whole suite reports these tests under "
    "other ids than the targeted command did, so no change of the code can make them pass: report status blocked and "
    "say so; a person fixes gates.test.targeted and runs l4 restart"
)
COLLECTION_AFTER_TARGETED = (
    "; the red step of this task ran only its new test files (L4-IMP-122): if no change of the code can make this "
    "file collect, report status blocked with a question that names the test file"
)
MAX_DISABLED_TESTS = 20


def _targeted_red_effect(
    wb: Workbench, task: Task, red: RedOutcome, attempt: int, why: GreenWhy, gate: GateResult
) -> str:
    """What a failed green attempt says about a targeted red (L4-IMP-121, L4-IMP-122). It records
    `task.red_check_disabled` once for the unit, so that its later red steps run the whole suite, for: a regressed test
    after green's own re-run, in a unit whose ledger holds a targeted red; and, when this task's own red was targeted,
    a red test that the whole run does not report at all, a collection error that names a file of that red, and a whole
    run with no readable report or a timeout (all three: a frozen red file may be the cause, and green cannot change
    it). The reason gets one suffix when this task's own red was targeted, except for the last. Driven by the ledger,
    never by the configuration: a unit whose key was set back to `full` still has its earlier targeted reds. The text of
    a reason is never read."""
    report = gate.report
    own = red.check == "targeted"
    tests: list[str] = []
    suffix = ""
    if why.regressed:
        kind, tests, suffix = "regressed", list(why.regressed), REGRESSED_AFTER_TARGETED
    elif not own:
        return ""
    elif report is None or gate.timed_out:
        kind = "green_no_report"
    elif report.collection_errors:
        kind, tests, suffix = (
            "green_collection",
            red_check.collection_names(report.collection_errors, red.files),
            COLLECTION_AFTER_TARGETED,
        )
        if not tests:
            return ""
    elif why[0].startswith("red tests still failing"):
        kind, tests, suffix = "ids_missing", [i for i in why[1] if i not in report.tests], MISSING_AFTER_TARGETED
        if not tests:
            return ""
    else:
        return ""
    events = _ledger_events(wb)
    if (kind != "regressed" or red_check.unit_targeted(events)) and not red_check.unit_switched(events):
        assert red.manifest is not None
        wb.emit(
            "task.red_check_disabled", task=task.key, attempt=attempt, why=kind,
            tests=sorted(tests)[:MAX_DISABLED_TESTS], red_sha=red.manifest.red_sha,
        )  # fmt: skip
    return suffix if own else ""


_FAILED_GATE = re.compile(r"^(lint|typecheck) gate `", re.MULTILINE)


def _near_pass(wb: Workbench, task: Task, attempt: int, static: str) -> NearPass | None:
    """The changes of a green attempt that failed only `static` (the text of `worse_static_gates`), taken before they
    are discarded; None when there are none or no gate can be named."""
    gates = tuple(dict.fromkeys(_FAILED_GATE.findall(static)))
    if not gates:
        return None
    files = tuple(sorted(p for p in wb.changed_files() if p != wb.ledger_rel))
    if worktree_secrets(wb.git, wb.redactor, files):  # as `agent_step` reads a step: a gate may have written them
        return None  # nothing is kept and nothing is said of the value
    patch = step_patch(wb)
    if not patch:
        return None
    return NearPass(
        task.key, attempt, wb.selected.profile_name, patch, hashlib.sha256(patch).hexdigest(), files, gates
    )  # fmt: skip


def freeze_test_paths(wb: Workbench, task: Task, base: str, *, keep: Collection[str] = (), phase: str) -> list[str]:
    """L4-IMP-006 (7): after green or a fix chore no path of the test or support globs differs from `base`, but the
    `keep` paths a human answer unfroze. A task with the human `[test-infra]` tag is exempt."""
    if has_human_tag(wb.ref.path, task.title, "test-infra"):
        return []
    tdd = wb.cfg.tdd
    return restore_test_paths(
        wb.git, base, test_globs=tdd.test_globs, support_globs=tdd.test_support_globs, keep=keep, events=wb,
        excludes=wb.excludes, phase=phase,
    )  # fmt: skip


def _freeze_refactor(wb: Workbench, task: Task, base: str) -> bool:
    """The step of a refactor chore: every changed path of the test or support globs goes back to `base` (a new one is
    removed), once, as `guard.restored{task, paths, reason: "feedback_refactor"}`. True when some other file changed."""
    tdd = wb.cfg.tdd
    globs = (*tdd.test_globs, *tdd.test_support_globs)
    changed = [p for p in sorted(set(wb.changed_files())) if p != wb.ledger_rel]
    frozen = [p for p in changed if _matches(globs, p)]
    for path in frozen:
        _put_back(wb, base, path, wb.git.run("cat-file", "-e", f"{base}:{path}", check=False).returncode == 0)
    if frozen:
        wb.emit("guard.restored", task=task.key, paths=frozen, reason="feedback_refactor")
    return len(frozen) < len(changed)


def proved_test_files(wb: Workbench) -> list[str]:
    """Every test or support file that a red step of the unit's family froze (`task.red_ok.frozen`), in any run: the
    files that carry the red-time proofs."""
    ledger_unit = wb.worktree / Path(wb.ledger_rel).parents[2]
    events = read_ledger(ledger_unit).events
    return sorted({str(f) for e in events if e.type == "task.red_ok" for f in e.data.get("frozen") or []})


def _ledger_events(wb: Workbench) -> list[LedgerEvent]:
    return read_ledger(wb.worktree / Path(wb.ledger_rel).parents[2]).events


def _log_text(gate: GateResult) -> str:
    try:
        return gate.log_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def reproduce_ci_steps(wb: Workbench, base: str, findings: Sequence[str]) -> list[ChoreCiStep]:
    """Decision 4: run each failing CI step of the chore's findings at the clean base. A step that fails there the way
    it failed in CI (`reproduction`) becomes `reproduced` and a must-pass gate of the chore; any other is `skipped`
    with its reason, and the chore runs as before. One run per base commit; an unchanged decision is not recorded
    again."""
    events = _ledger_events(wb)
    steps = chore_ci_steps(events, findings)
    if not steps:
        return []
    recorded = last_ci_steps(events)
    must: list[ChoreCiStep] = []
    with wb.at_clean_head():
        run_setup(wb)
        for step in steps:
            key = (base, step.job)
            cached = wb.ci_reproductions.get(key)
            if cached is None:
                gate = wb.run_gate(f"{STEP_GATE_PREFIX}{step.job}", step.command)
                cached = reproduction(
                    exit_code=gate.exit_code, timed_out=gate.timed_out, reason=gate.reason, ci_tail=step.tail,
                    step=step.step or step.command, local_log=_log_text(gate),
                )  # fmt: skip
                wb.ci_reproductions[key] = cached
            status, why = cached
            last = recorded.get((step.head, step.job))
            if last is None or last.data.get("status") != status or last.data.get("reason") != why:
                wb.emit(
                    "ci.step", job=step.job, head=step.head, step=step.step, command=step.command, status=status,
                    reason=why, source=f"{GITLAB_CI_RELPATH}@{step.head[:10]}",
                )  # fmt: skip
            if status == "reproduced":
                must.append(replace(step, status="reproduced"))
    return must


def ci_steps_reason(wb: Workbench, steps: Sequence[ChoreCiStep]) -> str:
    """Why a reproduced CI step still fails after the chore (decision 4); empty when all pass. The text holds the last
    lines of the tool's output, so the retry prompt shows the error."""
    for step in steps:
        gate = wb.run_gate(f"{STEP_GATE_PREFIX}{step.job}", step.command)
        if gate.status != "pass":
            tail = "\n".join(_log_text(gate).strip().splitlines()[-CI_REASON_LINES:])
            return f"{STEP_GATE_PREFIX}{step.job} still fails ({gate.reason}): `{step.command}`\n{tail}"
    return ""


def _undiscriminating(
    wb: Workbench, red: RedOutcome, unfreeze: Unfreeze, real: TestReport | None, task: Task
) -> tuple[str, HeldCheck | None]:
    """Decision 7: a corrected test must still fail against the red commit's code. Returns the reason it does not, or a
    hold when the `test-at-red` run could not decide (it ran no test or wrote no report, L4-IMP-060)."""
    assert red.manifest is not None
    ids = sorted(i for i in red.required if _test_file(wb, i) in unfreeze.paths)
    if not ids:
        return "", None
    at_red = fails_at_red(wb, red.manifest.red_sha, ids, real=real)
    if at_red.inconclusive:
        held = HeldCheck(
            task.key, "green", "at_red", (), tuple(ids), at_red.inconclusive, ("test-at-red",),
        )  # fmt: skip
        return "", held
    passing = at_red.failing_not
    return (
        f"the corrected test no longer discriminates: {_list(passing)} do not fail against the red commit's code"
        " (they pass, are skipped or did not run there)"
        if passing
        else ""
    ), None


def _regular_blob(wb: Workbench, rev: str, path: str) -> bytes | None:
    """`path` at `rev` when it is a regular file (never a symlink or a submodule) of at most `MAX_TASKS_BYTES`."""
    row = wb.git.run("ls-tree", rev, "--", path, check=False).stdout.split("\t")[0].split()
    if len(row) != 3 or row[1] != "blob" or row[0] not in ("100644", "100755"):
        return None
    data = wb.git.run_bytes("cat-file", "blob", row[2], check=False)
    return data if len(data) <= MAX_TASKS_BYTES else None


def _block_of(data: bytes, key: str, framework: Framework) -> str | None:
    """The text a person reviewed for the one task `key` of a `tasks.md` (its enclosing headings and its text block), or
    None when the file has none or several of that key."""
    tasks = parse_openspec_tasks(data) if framework is Framework.OPENSPEC else parse_kiro_tasks(data)
    found = [t for t in tasks if t.key == key]
    return task_context(data, found[0], framework) if len(found) == 1 else None


def named_task_text(wb: Workbench, task: Task) -> tuple[str, str] | None:
    """(source, text block) of a task whose text a person reviewed (D2 of unfreeze-and-answer), else None. The text is
    read at HEAD. Source `plan:<id>@<digest>`: the unit folder at HEAD has the digest that an active plan froze at
    activation. Source `base:<sha10>`: the same task key has the same text block on the fetched base branch. A fix unit
    and a follow-up unit have neither: the harness wrote their text."""
    unit_dir = wb.ref.path
    if read_fix_marker(unit_dir) is not None or read_follow_up_marker(unit_dir) is not None:
        return None
    path = f"{wb.unit_rel}/tasks.md"
    head = _regular_blob(wb, "HEAD", path)
    if head is None or (text := _block_of(head, task.key, wb.ref.framework)) is None:
        return None
    if wb.activated_digest and wb.activated_plan:
        try:
            digest = unit_digest(wb.git, "HEAD", wb.unit_rel)
        except RevisionMissing:  # FolderMissing is one
            digest = None
        if digest == wb.activated_digest:
            return f"plan:{wb.activated_plan}@{digest}", text
    ref = f"refs/remotes/origin/{wb.cfg.forge.base_branch}"
    sha = wb.git.rev_parse(ref)
    if sha is None or (base := _regular_blob(wb, ref, path)) is None:
        return None
    return (f"base:{sha[:10]}", text) if _block_of(base, task.key, wb.ref.framework) == text else None


def task_source(wb: Workbench, task: Task) -> str | None:
    """Whose reviewed text a task's own text block is (L4-IMP-014): `plan:<id>@<digest>`, `base:<sha10>` or None."""
    named = named_task_text(wb, task)
    return named[0] if named else None


def _answer_events(wb: Workbench) -> list[LedgerEvent]:
    """The ledger events that record a person's answers: the run's, and a fix unit's own (its questions file lives in
    its own folder)."""
    events = _ledger_events(wb)
    if (own := read_ledger(wb.ref.path).events) and wb.ref.path != wb.worktree / Path(wb.ledger_rel).parents[2]:
        events = [*events, *own]
    return events


def config_grant(wb: Workbench, task: Task, phase: str) -> Unfreeze:
    """The gate and runner configuration files that a person's answer opens for this step (L4-IMP-041, D8), computed
    before the agent runs and recorded as `task.config_opened{task, phase, paths, question, answer_sha256, kept}`. A tag
    in the task title is read by `revert_gate_config` itself."""
    file = QuestionsFile.load(wb.ref.path / QUESTIONS_FILENAME)
    if file is None:
        return Unfreeze()
    scope = task_scope(wb.provider.tasks(wb.ref), task.key)
    got = config_opened(
        file.questions, _answer_events(wb), scope, config_files(wb.cfg, wb.worktree, wb.git), phase=phase
    )
    if got.paths or got.kept:
        wb.emit(
            "task.config_opened", task=task.key, phase=phase, paths=list(got.paths), question=got.question,
            answer_sha256=got.answer_sha256, kept=[{"path": p, "why": why} for p, why in got.kept],
        )  # fmt: skip
    return got


def _unfreeze_parts(wb: Workbench, task: Task, manifest: FreezeManifest) -> tuple[Unfreeze, Unfreeze, str | None]:
    """(what human answers unfreeze, what the task's own text opens, that text's source)."""
    human = Unfreeze()
    file = QuestionsFile.load(wb.ref.path / QUESTIONS_FILENAME)
    if file is not None:
        from l4.delegate.settings import delegate_settings

        scope = task_scope(wb.provider.tasks(wb.ref), task.key)
        switch = delegate_settings(wb.git, wb.cfg.forge.base_branch).delegate.unfreeze  # the base branch's (D15)
        human = unfrozen(
            file.questions,
            _answer_events(wb),
            scope,
            manifest,
            delegate_unfreeze=switch,
            fix_task=read_fix_marker(wb.ref.path) is not None,
            fix_unit=wb.event_context.get("fix_unit") or None,  # a record of the parent's Q-001 is no fix unit's
        )
    named = named_task_text(wb, task)
    if named is None:
        return human, Unfreeze(), None

    def red_text(path: str) -> str | None:
        done = wb.git.run("show", f"{manifest.red_sha}:{path}", check=False)
        return done.stdout if done.returncode == 0 else None

    by_text = named_by_task(named[1], manifest, source=named[0], red_text=red_text)
    taken = set(human.paths)  # a person's answer wins: the path is listed once, under the answer
    grants = tuple(
        replace(g, paths=paths) for g in by_text.grants if (paths := tuple(p for p in g.paths if p not in taken))
    )
    return human, Unfreeze(grants, tuple((p, w) for p, w in by_text.kept if p not in taken)), named[0]


def _combine(human: Unfreeze, named: Unfreeze) -> Unfreeze:
    return Unfreeze((*human.grants, *named.grants), (*human.kept, *named.kept))


def unfreeze_for(wb: Workbench, task: Task, manifest: FreezeManifest) -> Unfreeze:
    """The frozen files of `manifest` that this task's green may change: what a human answer to a question holding
    this task names (decision 6; L4-IMP-015), and the support files its own reviewed text names (L4-IMP-014)."""
    human, named, _ = _unfreeze_parts(wb, task, manifest)
    return _combine(human, named)


def _symlinked_part(wb: Workbench, path: str) -> str | None:
    """The first component of `path` (a file or a parent folder) that is a symlink in the work tree."""
    parts = path.split("/")
    for i in range(len(parts)):
        if (wb.worktree.joinpath(*parts[: i + 1])).is_symlink():
            return "/".join(parts[: i + 1])
    return None


def _opened_problem(
    wb: Workbench, red_sha: str, path: str, *, by_text: bool, modules: Collection[str], helper: bool = False
) -> str | None:
    """Why the opened file `path` cannot stay (L4-IMP-016), or None. A symlink in the path, a deletion and the three
    rules of `check_opened`."""
    if _symlinked_part(wb, path) is not None:
        return "a symlink"
    target = wb.worktree / path
    if not target.exists():
        return "deleted"
    if not target.is_file():
        return "not a regular file"
    before = wb.git.run("show", f"{red_sha}:{path}", check=False).stdout
    after = target.read_text(encoding="utf-8", errors="replace")
    if helper:  # L4-IMP-083: a helper red added is filled in; its names and signatures stay
        return check_filled_helper(before, after, unit_modules=modules)
    return check_opened(before, after, named_by_task=by_text, unit_modules=modules)


def _check_opened(wb: Workbench, red: RedOutcome, unfreeze: Unfreeze, manifest: FreezeManifest) -> None:
    """After the agent step and before the frozen files are put back: each opened `.py` file keeps the three rules
    (all for a file the task's text opened, rule 3 for a support file a human answer unfroze). A file that breaks one is
    put back to its red version and recorded as `guard.violation{rule: "opened file"}`."""
    by_text = {p for g in unfreeze.grants if g.reason == "named_by_task" for p in g.paths}
    helpers = {p for g in unfreeze.grants if g.helper for p in g.paths}
    support = {p for p, f in manifest.files.items() if f.kind == "support"}
    checked = sorted(p for p in unfreeze.paths if p.endswith(".py") and (p in by_text or p in support))
    if not checked:
        return
    modules = unit_modules({*wb.branch_changed_files(), *wb.changed_files()}, wb.cfg)
    for path in checked:
        why = _opened_problem(
            wb, manifest.red_sha, path, by_text=path in by_text, modules=modules, helper=path in helpers
        )
        if why is None:
            continue
        broken = _symlinked_part(wb, path)
        if broken is not None:
            wb.worktree.joinpath(broken).unlink()  # the link goes, and the red version of what it replaced comes back
        wb.git.run("checkout", manifest.red_sha, "--", f":(literal){broken or path}")
        wb.emit("guard.violation", rule="opened file", path=path, phase="green", why=why, action="restored")


# Why a unit's own test file was put back (`appended_only`): the next attempt's guard note says what may be appended.
_APPEND_RULE = (
    "to this unit's own test files only new tests may be appended: test functions and classes whose only decorators "
    "are pytest marks, imports and constant values, every existing statement as it is; a fixture, any other "
    "decorator, a module-level mark, an xunit setup or a value computed by a call goes in a new test file"
)


@dataclass
class TestChoreReview:
    __test__ = False  # not a pytest class

    kept: list[str] = field(default_factory=list)  # new or appended-to test files that stay
    non_test: list[str] = field(default_factory=list)  # changed files that are no test file: the attempt fails
    restored: list[str] = field(default_factory=list)  # paths put back to the base (a replay does not expect them)
    tampered: list[str] = field(default_factory=list)  # the test files among them, recorded as `guard.test_tamper`


def review_test_chore(wb: Workbench, base: str, own_tests: Collection[str]) -> TestChoreReview:
    """What a test chore (a coverage hold's task) may change (M1.11 decision 7): new test files stay, and so do new
    tests appended to the unit's own test files (`own_tests`: the files its red steps froze) when `appended_only`
    holds. Any other change to an existing test file is put back (`guard.test_tamper`), and a new or changed
    test-support file (`conftest.py`, fixtures, an ignore file) is put back too (`guard.violation`): an autouse fixture
    there would reach every existing test. A changed file that is no test file is reported, not touched: the caller
    fails the attempt."""
    tdd = wb.cfg.tdd
    support = (*tdd.test_support_globs, *IGNORE_FILE_GLOBS)
    review = TestChoreReview()
    for path in sorted(p for p in set(wb.changed_files()) if p != wb.ledger_rel):
        target = wb.worktree / path
        existed = wb.git.run("cat-file", "-e", f"{base}:{path}", check=False).returncode == 0
        if _matches(support, path):
            _put_back(wb, base, path, existed)
            review.restored.append(path)
            wb.emit("guard.violation", path=path, rule="test support file", action="restored", phase="single")
        elif _matches(tdd.test_globs, path):
            if not existed or (path in own_tests and _appended(wb, base, path, target)):
                review.kept.append(path)
            else:
                _put_back(wb, base, path, existed)
                review.restored.append(path)
                review.tampered.append(path)
                why = _APPEND_RULE if path in own_tests else ""
                wb.emit("guard.test_tamper", path=path, phase="single", **({"reason": why} if why else {}))
        else:
            review.non_test.append(path)
    return review


def _put_back(wb: Workbench, base: str, path: str, existed: bool) -> None:
    restore_to_base(wb, base, path)  # a link at or above the path is removed, never followed


def _appended(wb: Workbench, base: str, path: str, target: Path) -> bool:
    if target.is_symlink() or not target.is_file():
        return False
    before = wb.git.run("show", f"{base}:{path}", check=False).stdout
    return appended_only(before, target.read_text(encoding="utf-8", errors="replace"))


_CALLS_WRONG = re.compile(
    r"\b(wrong|bug|buggy|incorrect|broken|defect|should not|must not|shouldn't|mustn't|should be removed|"
    r"must be removed|instead of)\b",
    re.I,
)
_DECIDED = re.compile(r"Decided by \w+ in (?P<text>(?:Q-\d+:.*?))\. (?=[A-Z]|$)", re.S)


def decision_calling_code_wrong(wb: Workbench, findings: Sequence[str]) -> tuple[str, str] | None:
    """(question ids, decision text) of the human decision that opens a task of these findings, when it says that the
    code is wrong (M1.12 F1): read from the fix unit's proposal, where every finding line starts with the decision. A
    chore that may only add tests can then not pass honestly with tests that all pass against that code."""
    try:
        proposal = (wb.ref.path / "proposal.md").read_text(encoding="utf-8")
    except OSError:
        return None
    for line in proposal.splitlines():
        if not any(f in line for f in findings):
            continue
        found = _DECIDED.search(line)
        if found is not None and _CALLS_WRONG.search(found.group("text")):
            text = found.group("text")
            return ", ".join(dict.fromkeys(re.findall(r"Q-\d+", text.split(":", 1)[0] + ":"))) or "the decision", text
    return None


CRITERION_IN_TITLE = re.compile(r"\bC-[0-9a-f]{8}\b")  # a task of a fix unit that cites a criterion (W-C1)


def _discriminating_tests(wb: Workbench, added: Sequence[str], task: Task) -> tuple[list[str], str, HeldCheck | None]:
    """(the added tests that look at the answer, the reason when none does, a hold when the runs could not decide).
    A tests chore that cites a criterion is checked as the verifier would a round later (`discriminate_extra`,
    L4-VER-009): a test counts when it fails by assertion when the project's functions answer their zero value, or on
    the unit base's code. With no unit base the chore is accepted: the verifier still decides at verification. When
    every added test is inconclusive (the runs could not decide, could not reach a test in another language, or could
    not be made: a project whose code is not Python, L4-VER-050) the chore is held with a harness question, like a red
    step (L4-IMP-063): accepting it would let an agent pass a chore with tests that were made unrunnable on purpose; its
    `Runs:` line names the runs that were made, none when none was. When some added tests are rejected and the others
    inconclusive the attempt fails, and the reason lists only the rejected ones as passing both runs, and each
    inconclusive one apart with its reason."""
    base_sha = unit_base(wb)
    if base_sha is None:
        return [], "", None
    outcome = discriminate_extra(wb, list(added), base_sha)
    if outcome.accepted:
        return sorted(outcome.accepted), "", None
    if added and all(t in outcome.inconclusive for t in added):  # the runs could not decide, or none could be made
        reason = outcome.inconclusive[sorted(added)[0]]
        held = HeldCheck(task.key, "green", "tests", (), tuple(sorted(added)), reason, outcome.made)
        return [], "", held
    shown = ", ".join([t for t in sorted(added) if t not in outcome.inconclusive][:MAX_LISTED])
    apart = "; ".join(
        f"{t}: inconclusive: {outcome.inconclusive[t]}" for t in sorted(outcome.inconclusive)[:MAX_LISTED]
    )
    inconclusive = f" Inconclusive, not counted as passing: {apart}." if apart else ""
    zero, base = ("test-extra-zero" in outcome.made), ("test-extra-base" in outcome.made)
    runs = (
        "when the project's functions answer their zero value and on the unit's base code"
        if zero == base
        else "when the project's functions answer their zero value"
        if zero
        else "on the unit's base code"
    )  # no run recorded: both
    why = (
        f"none of the tests you added looks at the answer: they pass {runs} ({shown}).{inconclusive} Assert the value "
        "the cited criterion's scenario names, through the interface the design names, so that a wrong implementation "
        "fails by assertion"
    )
    return [], why, None


def _already_done(wb: Workbench, task: Task, findings: Sequence[str], attempt: int) -> GreenOutcome:
    """The task of a retaken feedback item that has nothing left to change (review #8 follow-up): no file of the
    project changes; the task is ticked, the commit carries `L4-TDD: already-done` and the ledger says why, so that the
    parent is verified again and the judge looks at the item once more."""
    named = re.findall(r"\bFB-\d{3}\b", " ".join([task.title, *findings]))
    item = ", ".join(dict.fromkeys(named)) or ", ".join(findings)
    reason = f"retaken {item}: nothing left to change"
    wb.provider.set_marker(wb.ref, task.key, Marker.DONE)
    parents = tick_completed_parents(wb.provider, wb.ref)
    sha = wb.commit(
        f"fix({wb.ref.name}): {task.title} already done [skip ci]", task=task.key, attempt=attempt, phase="single",
        tdd="already-done",
    )  # fmt: skip
    wb.emit(
        "task.done", task=task.key, sha=sha, parents=parents, tdd="already-done", reason=reason,
        findings=list(findings),
    )  # fmt: skip
    wb.push()
    return GreenOutcome("ok", sha=sha)


@dataclass(frozen=True)
class E2eScope:
    """What a fix chore owes the e2e gate (L4-IMP-090). `ids`: tests its report must hold and that must pass (from the
    parent round's `failures`; empty when the round does not tell). `whole_gate`: the task holds an `e2e gate failed`
    finding, so the gate itself must pass, whatever the round recorded. `parent_tests`: test -> status in the parent
    round, the base of the no-regression rule; `parent_e2e` says which of them are browser tests."""

    ids: list[str]
    whole_gate: bool
    parent_tests: Mapping[str, str]
    parent_e2e: frozenset[str] = frozenset()  # the parent round's e2e test ids (older verdicts: none known)


def _parent_verdict(wb: Workbench) -> dict[str, Any] | None:
    """The stored verdict of the round that spawned this fix unit: `fix.spawned.verify_round` of this fix unit in the
    parent's ledger, read from the parent's folder. None for a round that is not on record (a recovered fix unit)."""
    spawned = [e for e in _ledger_events(wb) if e.type == "fix.spawned" and e.data.get("fix_unit") == wb.ref.name]
    round_no = spawned[-1].data.get("verify_round") if spawned else None
    if not isinstance(round_no, int):
        return None
    from l4.verifier.evidence import read_verdict  # evidence -> report -> judge -> this module

    return read_verdict(wb.worktree / Path(wb.ledger_rel).parents[2], round_no)


def fix_failure_text(wb: Workbench, findings: Sequence[str]) -> str:
    """L4-IMP-102: the failure block (`failure_block`) of the tests that the stored findings `findings` of the round
    that spawned this fix unit name, for a fix chore's prompt and questions. Empty when the round is not on record (a
    recovered fix unit) or its verdict has no `failures` (an older harness)."""
    verdict = _parent_verdict(wb)
    failures = (verdict or {}).get("failures")
    if not isinstance(failures, dict):
        return ""
    ids: set[str] = set()
    for stored in (verdict or {}).get("findings") or []:
        if isinstance(stored, dict) and stored.get("id") in findings:
            ids.update(shown_failure_ids(failures, str(stored.get("title") or ""), str(stored.get("detail") or "")))
    return failure_block(failures, ids)


def _e2e_chore_scope(wb: Workbench, findings: Sequence[str]) -> E2eScope | None:
    """The e2e duty of a fix chore, or None when the gate is not configured or no finding of the task is about it. The
    round is `fix.spawned.verify_round` of this fix unit in the parent's ledger, its verdict is read from the parent's
    folder; a round that is not on record (a recovered fix unit, an older verdict) leaves `ids` empty, not the duty."""
    if not e2e_configured(wb.cfg):
        return None
    whole = finding_id("e2e gate failed") in findings
    verdict = _parent_verdict(wb)
    ids = e2e_ids_of(verdict, findings)
    if not whole and not ids:
        return None
    tests = (verdict or {}).get("tests")
    parent = {str(i): str(st) for i, st in tests.items()} if isinstance(tests, dict) else {}
    known = (verdict or {}).get("e2e_tests")
    return E2eScope(ids, whole, parent, frozenset(str(i) for i in known) if isinstance(known, list) else frozenset())


def _changed_between(wb: Workbench, before: str, after: str | None) -> list[str]:
    """The paths that differ between `before` and `after` (None: the work tree, untracked files included). A git error
    is raised: the caller says so, it does not read it as "nothing changed"."""
    args = ["diff", "--name-only", "-z", "--no-renames", before]
    if after is not None:
        args.append(after)
    raw = wb.git.run_bytes(*args, "--")
    names = {os.fsdecode(name) for name in raw.split(b"\0") if name}
    if after is None:
        names.update(wb.changed_files())  # `git diff` does not list a file git does not know yet
    return sorted(names)


def _source_at(wb: Workbench, rev: str | None, path: str) -> str:
    """`path` at `rev` (None: in the work tree) as text; empty when it is absent or not a regular file."""
    if rev is None:
        if linked_component(wb.worktree, path) is not None:
            return ""
        try:
            held = read_inside(wb.worktree, path, limit=MAX_SNAPSHOT_BYTES)
        except UnsafeFile:
            return ""
        data = None if held is None else held[0]
    else:
        data = _regular_blob(wb, rev, path)
    return "" if data is None else data.decode("utf-8", errors="replace")


def task_browser_tests(wb: Workbench, before: str, after: str | None) -> tuple[tuple[str, str], ...]:
    """The browser tests of a task (L4-IMP-101): `(path, name)` of the test functions that pytest would collect from the
    Python files under the e2e test directory (`python_files` `test_*.py` or `*_test.py`; a fixture or a helper named
    `test*`, a method of a class that is not `Test*` or that has an `__init__`, and a file of another language are no
    tests) and that were added or whose own definition changed between `before` and `after` (None: the work tree). What
    a test reads (an autouse fixture, `pytestmark`, a constant) does not make it the task's. A support file
    (`conftest.py`, `__init__.py`, a `tdd.test_support_globs` file) and a file under a link add none; a file that does
    not parse at `after` gives none: the unit gate speaks for it. A git error gives none and a ledger note
    (`e2e.task_tests_unread`), so that nothing runs for a task whose tests could not be read, and the step goes on."""
    directory = e2e_test_dir(wb.cfg.gates.e2e, wb.worktree).rstrip("/")
    found: list[tuple[str, str]] = []
    try:
        for path in _changed_between(wb, before, after):
            if (
                not path.startswith(f"{directory}/")
                or not is_pytest_file(path)
                or path.rsplit("/", 1)[-1] == "conftest.py"
                or _matches(wb.cfg.tdd.test_support_globs, path)
            ):
                continue
            text = _source_at(wb, after, path)
            now = facts_of(text)
            if not now:
                continue
            old = facts_of(_source_at(wb, before, path)) or {}
            for test in sorted(collectable_tests(text) & now.keys()):
                was = old.get(test)
                if was is None or was.parts != now[test].parts:
                    found.append((path, test))
    except GitError as exc:
        log.warning("%s: the task's browser tests could not be read from git: %s", wb.ref.id, exc)
        wb.emit("e2e.task_tests_unread", before=before, after=after, reason=str(exc)[:300])
        return ()
    return tuple(sorted(found))


MAX_SNAPSHOT_BYTES = 1_000_000  # an agent-edited file the gates may rewrite is kept this far, to be put back


def _tree_state(wb: Workbench) -> dict[str, tuple[str, bytes | None]]:
    """Path -> (digest, content) of every changed path now, so that what a later gate writes can be told from the step's
    own edits. Nothing is followed: a path under a link is a `link:` entry without a read, and a file is read with
    `read_inside` up to `MAX_SNAPSHOT_BYTES` (a larger one is fingerprinted by its size and time, never read)."""
    state: dict[str, tuple[str, bytes | None]] = {}
    for path in wb.changed_files():
        target = wb.worktree / path
        if (link := linked_component(wb.worktree, path)) is not None:
            state[path] = (f"link:{link}", None)
            continue
        try:
            held = read_inside(wb.worktree, path, limit=MAX_SNAPSHOT_BYTES)
        except UnsafeFile:  # too large, or not a regular file
            info = target.lstat()
            state[path] = (f"stat:{info.st_size}:{info.st_mtime_ns}", None)
            continue
        state[path] = ("", None) if held is None else (hashlib.sha256(held[0]).hexdigest(), held[0])
    return state


def _drop_gate_output(
    wb: Workbench,
    task: Task,
    base: str,
    before: dict[str, tuple[str, bytes | None]],
    keep: Collection[str] = (),
    *,
    freeze_phase: str | None = "single",
) -> None:
    """A gate run is not part of the chore (build output, `test-results/`, a new snapshot baseline, a lock file the
    build rewrote): a path that is new since `before` goes back to `base`, a path the step had edited and a gate
    changed gets the step's content back, and the test-path freeze runs once more. A gate runs agent-written code with
    the tree writable, so a link it planted comes first (L4-SEC-020): it is removed and recorded as a planted link,
    which stops the unit like any other (`stop_on_unsafe`), and every write goes through `write_inside`, never through
    a path a link stands on. `keep`: the test files a repair chore changed (L4-IMP-091), which the freeze leaves.
    `freeze_phase`: the phase the test-path freeze runs as ("single" for a fix chore, "green" for a green step); None
    skips it, for a red step whose test files are its own work (L4-IMP-101)."""
    after = _tree_state(wb)
    for path in dict.fromkeys([*after, *before]):
        if (link := linked_component(wb.worktree, path)) is not None:
            wb.refused_write(LinkedPath(link), path=path, where="e2e run")
    after = _tree_state(wb)
    touched = []
    for path, (digest, _) in after.items():
        if _reusable_change(wb, path):
            continue
        if path not in before:
            restore_to_base(wb, base, path)
            touched.append(path)
        elif before[path][0] != digest and before[path][1] is not None:
            _put(wb, path, before[path][1], None, "e2e run")
    for path in before:
        if path not in after and not _reusable_change(wb, path) and before[path][1] is not None:
            _put(wb, path, before[path][1], None, "e2e run")  # a gate deleted a file the step had written
    if freeze_phase is not None:
        touched += freeze_test_paths(wb, task, base, keep=keep, phase=freeze_phase)
    release_replay(wb, touched)


def _log_tail(wb: Workbench, path: Path | None) -> str:
    if path is None:
        return ""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    # redact the whole log, then cut: a block the cut would split is already gone, and one that the log itself holds
    # half is removed to the edge by the excerpt rule (the same rule as every failure excerpt)
    redact = wb.redactor.redact_text
    return _redact_keys(redact, redact(text)[-MAX_LOG_EXCERPT:])


MAX_LOG_EXCERPT = 2000


def _e2e_chore_reason(
    wb: Workbench, task: Task, base: str, scope: E2eScope, keep: Collection[str] = ()
) -> tuple[str, str]:
    """After the test gate (L4-IMP-090): `gates.build` when it is configured, then the e2e gate, with `scope.ids` as
    the tests its report must hold and that must pass. A task with an `e2e gate failed` finding needs the whole gate to
    pass, judged as step 3 judges it; any other task also needs that no test that passed in the parent round fails now.
    Returns (the reason the attempt fails, "" when it does not; the failure text of the tests that did not pass). A
    server that is not ready is a failed attempt, not an error of the run. What the runs write into the tree is put
    away afterwards, so that the commit holds the step's work only."""
    before = _tree_state(wb)
    try:
        return _e2e_chore_run(wb, scope)
    finally:
        _drop_gate_output(wb, task, base, before, keep)


def _e2e_chore_run(wb: Workbench, scope: E2eScope) -> tuple[str, str]:
    built = run_build_only(wb)
    if not built.ok:
        return f"gates.build failed before the e2e gate: {built.findings[0].detail}", ""
    try:
        run = run_e2e(wb, name="e2e-chore", must_contain=scope.ids)
    except ServerNotReady as exc:
        name = exc.log_path.name if exc.log_path is not None else "the gate log"
        return f"the e2e server was not ready (see {name})", _log_tail(wb, exc.log_path)
    report = run.gate.report
    unpassed = [i for i in scope.ids if report is None or i not in report.tests or report.tests[i].status != "passed"]
    regressed = (
        sorted(
            i
            for i, state in scope.parent_tests.items()
            if state == "passed"
            and (i in report.tests or i in scope.parent_e2e)
            and (i not in report.tests or report.tests[i].status in ("failed", "error"))
        )
        if report is not None
        else []
    )
    reason = ""
    if scope.whole_gate:
        judged = judge_e2e(wb, run.gate)
        reason = "" if judged.ok else judged.findings[0].detail
    elif report is None:
        reason = f"the e2e gate produced no readable report ({run.gate.reason})"
    if not reason and unpassed:
        reason = f"the e2e tests of the finding do not pass: {_list(unpassed)}"
    if not reason and regressed:
        reason = f"e2e tests that passed in the parent round fail now: {_list(regressed)}"
    if not reason or report is None:
        return reason, ""
    named = [
        i
        for i in dict.fromkeys([*unpassed, *regressed, *report.tests])
        if i in report.tests and report.tests[i].status in ("failed", "error")
    ]
    return reason, excerpter(wb)(report, named[:MAX_LISTED]) if named else ""


def _py_files(wb: Workbench) -> frozenset[str]:
    """Every Python file of the tree (tracked or new, not ignored): what a report's modules are resolved against."""
    raw = wb.git.run_bytes("ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", "*.py", check=False)
    return frozenset(os.fsdecode(name) for name in raw.split(b"\0") if name)


def _e2e_skip_reason(wb: Workbench, unit_ids: Iterable[str]) -> str:
    """Why the e2e gate cannot tell a task's browser tests from the other tests of its directory (L4-IMP-101), else "":
    the e2e command selects tests with `-m` or `-k`, so its report holds only part of the directory, or the unit gate
    reports tests of the same directory (`pytest tests -m browser`), so every unit test would be a browser test."""
    if option := selecting_option(wb.cfg.gates.e2e.command):
        return f"the e2e command selects tests with `{option}`, so its report holds only part of the e2e directory"
    directory = e2e_test_dir(wb.cfg.gates.e2e, wb.worktree).rstrip("/")
    if shared := shared_with_unit_gate(directory, unit_ids, _py_files(wb)):
        return f"the e2e directory `{directory}/` also holds tests of the unit gate ({_list(shared)})"
    return ""


def _runnable_browser_tests(
    wb: Workbench, task: Task, phase: str, tests: tuple[tuple[str, str], ...], unit_ids: Iterable[str]
) -> tuple[tuple[str, str], ...]:
    """`tests`, or none when the task-step e2e run is skipped (`_e2e_skip_reason`): no build and no e2e run is paid for,
    the reason is a ledger note (`e2e.task_run_skipped`) and a log line, and step 3 runs the browser tests as before."""
    if not tests or not (why := _e2e_skip_reason(wb, unit_ids)):
        return tests
    log.warning("%s: task %s: no e2e run in the %s step, verification step 3 runs the browser tests: %s",
                wb.ref.id, task.key, phase, why)  # fmt: skip
    wb.emit("e2e.task_run_skipped", task=task.key, phase=phase, reason=why, tests=[f"{p}::{n}" for p, n in tests])
    return ()


def task_runs_e2e(wb: Workbench, red_sha: str, unit_ids: Iterable[str] = ()) -> bool:
    """Whether the green step that follows the red commit `red_sha` will run the build and the e2e gate (L4-IMP-101):
    the gate is configured, the red commit has browser tests, and the run is not skipped (`_e2e_skip_reason`).
    `unit_ids`: the ids of the unit gate's report before the step; the shared-directory test of this very step is not
    known yet, so the answer may be true for a step that then skips the run (the run deadline's cap is then a little
    high)."""
    return (
        e2e_configured(wb.cfg)
        and bool(task_browser_tests(wb, f"{red_sha}^", red_sha))
        and not _e2e_skip_reason(wb, unit_ids)
    )


def _task_e2e_reason(
    wb: Workbench,
    task: Task,
    base: str,
    tests: Sequence[tuple[str, str]],
    keep: Collection[str] = (),
    freeze_phase: str | None = "green",
    phase: str = "green",
) -> tuple[str, str]:
    """After the checks of a step that completes a task (L4-IMP-101): `gates.build` when it is configured, then the e2e
    gate. The attempt fails only when a browser test of the task (`task_browser_tests`) is in the e2e report as failed
    or errored, the gate timed out, the report cannot be read, a module of the task did not collect, the build failed
    or the server was not ready. A task test that the report does not show (not collected, a module name two files
    fit, only skipped) does not block: it is a ledger note (`e2e.task_tests_unseen`) and a log line, and verification
    step 3 runs it as before. Returns (the reason the attempt fails, "" when it does not; the failure text of the tests
    that failed). What the runs write into the tree is put away afterwards, as for a fix chore, so that the commit
    holds the step's work only."""
    before = _tree_state(wb)
    try:
        run = _task_e2e_run(wb, task, tests, phase)
        return run.reason, run.excerpt
    finally:
        _drop_gate_output(wb, task, base, before, keep, freeze_phase=freeze_phase)


@dataclass(frozen=True)
class TaskE2e:
    """The outcome of the e2e run of a task's browser tests (L4-IMP-101, L4-IMP-108): why the attempt fails ("" when
    it does not) with the failure text, `passed` (id -> the report's case of every id of a task test that passed, for a
    test with no failed or errored id), `unseen` (`path::name` of a test the report does not show passing) and the
    `report` the gate gave, when it gave one."""

    reason: str = ""
    excerpt: str = ""
    passed: Mapping[str, TestCase] = field(default_factory=dict)
    unseen: tuple[str, ...] = ()
    report: TestReport | None = None  # the e2e gate's report, when it was read


def _chore_browser_tests(wb: Workbench, task: Task, base: str, tests: Sequence[tuple[str, str]]) -> TaskE2e:
    """After the test gate of a test chore (L4-IMP-108): `gates.build` when it is configured, then the e2e gate, judged
    as a green step judges it (`_task_e2e_run`); what a browser test that the report shows passed counts as an added
    test of the chore. What the runs write into the tree is put away, but the step's own test files stay: the
    test-path freeze that a fix chore needs would put them back."""
    before = _tree_state(wb)
    try:
        return _task_e2e_run(wb, task, tests, "single", name="e2e-test-chore")
    finally:
        _drop_gate_output(wb, task, base, before, (), freeze_phase=None)


def _task_e2e_run(
    wb: Workbench, task: Task, tests: Sequence[tuple[str, str]], phase: str, name: str = "e2e-task"
) -> TaskE2e:
    built = run_build_only(wb)
    if not built.ok:
        return TaskE2e(f"gates.build failed before the e2e gate: {built.findings[0].detail}")
    try:
        run = run_e2e(wb, name=name)  # no `must_contain`: pytest-playwright adds `[chromium]` to every id
    except ServerNotReady as exc:
        log_name = exc.log_path.name if exc.log_path is not None else "the gate log"
        return TaskE2e(f"the e2e server was not ready (see {log_name})", _log_tail(wb, exc.log_path))
    gate = run.gate
    report = gate.report
    if gate.timed_out:
        return TaskE2e(f"the e2e gate {gate.reason}")
    if report is None:
        return TaskE2e(f"the e2e gate produced no readable report ({gate.reason})")
    files = _py_files(wb)
    task_files = {path for path, _ in tests}
    directory = e2e_test_dir(wb.cfg.gates.e2e, wb.worktree)  # the report holds only tests under it
    uncollected = sorted(
        name for name, file in module_files(report.collection_errors, files, directory).items() if file in task_files
    )
    if uncollected:
        return TaskE2e(f"browser tests not collected: {', '.join(uncollected)}")
    match = match_task_tests(report.tests, tests, files, directory)
    failing: list[str] = []
    unseen: list[str] = []
    passed: dict[str, TestCase] = {}
    for path, test in tests:
        ids = match.found.get((path, test), [])
        if bad := [i for i in ids if report.tests[i].status in ("failed", "error")]:
            failing += bad
        elif not (ok := [i for i in ids if report.tests[i].status == "passed"]):
            unseen.append(f"{path}::{test}")  # no id, or every id skipped
        else:
            passed.update({i: report.tests[i] for i in ok})
    if unseen:
        ambiguous = f"; ambiguous module name: {_list(match.ambiguous)}" if match.ambiguous else ""
        log.warning(
            "%s: task %s: browser tests not seen in the e2e report (verification step 3 runs them as before): %s%s",
            wb.ref.id, task.key, _list(unseen), ambiguous,
        )  # fmt: skip
        wb.emit(
            "e2e.task_tests_unseen", task=task.key, phase=phase, tests=unseen, ambiguous=match.ambiguous[:MAX_LISTED]
        )
    if failing:
        reason = f"the task's browser tests do not pass: {_list(failing)}"
        return TaskE2e(reason, excerpter(wb)(report, failing[:MAX_LISTED]), unseen=tuple(unseen), report=report)
    return TaskE2e(passed=passed, unseen=tuple(unseen), report=report)


REPAIR_SCOPE_RULE = (
    "repair scope"  # the `guard.violation` rule of a path a repair step changed and the harness put back
)
REPAIR_FILE_BYTES = MAX_SNAPSHOT_BYTES  # a test file a repair reads, at most


@dataclass(frozen=True)
class RepairScope:
    """What a repair chore may touch (L4-IMP-091): `tests` (recorded id -> the test, re-derived from git, never taken
    from the marker), their `files`, and the e2e duty of the task when some of them failed in the e2e gate."""

    tests: Mapping[str, RepairTest]
    e2e: E2eScope | None

    @property
    def files(self) -> list[str]:
        return sorted({t.path for t in self.tests.values()})

    def names_in(self, path: str) -> list[str]:
        return sorted({t.name for t in self.tests.values() if t.path == path})


def _repair_scope(wb: Workbench, findings: Sequence[str]) -> RepairScope | str:
    """The tests a repair chore for these findings may repair, or why there are none. The ids are those the findings
    fail on in the round that spawned this fix unit (whole: a cut list, a module that did not collect or a cut record
    list is not proof), and every one must still qualify (`repair_candidates`, asked of git now): a marker that names a
    test which is not the unit's own new one, or a failure by assertion, makes no repair."""
    verdict = _parent_verdict(wb)
    if verdict is None:
        return (
            "the round that spawned this fix unit is not on record, so the failing tests of the finding are not known: "
            "a repair needs them"
        )
    failures, dropped = verdict.get("failures"), verdict.get("failures_dropped")
    stored = {str(s["id"]): s for s in verdict.get("findings") or [] if isinstance(s, dict) and "id" in s}
    ids: set[str] = set()
    for finding in findings:
        record = stored.get(finding)
        got = (
            None
            if record is None
            else finding_test_ids(
                str(record.get("title") or ""),
                str(record.get("detail") or ""),
                failures,
                dropped if isinstance(dropped, int) else 0,
            )
        )
        if got is None:
            return f"the failing tests of the finding {finding} are not on record whole in the round that spawned it"
        ids |= got
    candidates = repair_candidates(wb, failures)
    if refused := sorted(ids - set(candidates)):
        return (
            f"not tests a repair may change: {_list(refused)}. A repair changes only the unit's own new tests (added "
            "by one of its red steps, in a Python test file) that failed with an error of their own, not an assertion"
        )
    tests = {i: candidates[i] for i in sorted(ids)}
    e2e = None
    if e2e_ids := sorted(i for i, t in tests.items() if t.gate == "e2e"):
        duty = _e2e_chore_scope(wb, findings)
        if duty is None:
            return "the e2e gate is not configured, so a test that failed in it cannot be repaired here"
        e2e = replace(duty, ids=sorted({*duty.ids, *e2e_ids}))
    return RepairScope(tests, e2e)


def _repair_line(test: RepairTest) -> str:
    return f"{test.path}::{test.name} ({test.kind}, gate {test.gate}): {test.message}"


def _repair_review(wb: Workbench, base: str, scope: RepairScope) -> tuple[str, dict[str, str]]:
    """After the step: whatever it changed outside the repaired tests' files goes back to `base` (a link at or above a
    path is removed, never followed), and each of those files must keep the rules of `check_repair`, else it goes back
    too. Returns (why the attempt fails, "" when it does not; the digest of each file that stays)."""
    files = set(scope.files)
    changed = [p for p in sorted(set(wb.changed_files())) if not _reusable_change(wb, p)]
    linked = [p for p in changed if linked_component(wb.worktree, p) is not None]
    outside = [p for p in changed if p not in files and p not in linked]
    for path in (*linked, *outside):
        wb.emit(
            "guard.violation", path=path, rule=REPAIR_SCOPE_RULE, action="restored", phase="single",
            region="a symbolic link" if path in linked else "a repair changes only the failing tests' definitions",
        )  # fmt: skip
        restore_to_base(wb, base, path)
    release_replay(wb, [*linked, *outside])
    problems: list[str] = []
    if linked:
        problems.append(f"the step put a symbolic link at {_list(linked)}; the harness removed it")
    if outside:
        problems.append(
            f"a repair changes only the failing tests' files ({_list(scope.files)}); the step changed "
            f"{_list(outside)}, which the harness put back"
        )
    kept: dict[str, str] = {}
    for path in scope.files:
        if path in linked:
            continue
        try:
            held = read_inside(wb.worktree, path, limit=REPAIR_FILE_BYTES)
        except UnsafeFile as exc:
            restore_to_base(wb, base, path)
            problems.append(f"{path} is not a regular file the harness can read ({exc})")
            continue
        was = _regular_blob(wb, base, path)
        if held is None or was is None:
            restore_to_base(wb, base, path)
            problems.append(f"{path} was deleted" if held is None else f"{path} could not be compared")
            continue
        if held[0] == was:
            continue
        why = repair_reason(check_repair_files(was, held[0], scope.names_in(path)))
        if why:
            problems.append(f"{path}: {why}")
            restore_to_base(wb, base, path)
            continue
        kept[path] = hashlib.sha256(held[0]).hexdigest()
    if not problems and not kept:
        problems.append(f"nothing changed: the step edited none of the failing tests' files ({_list(scope.files)})")
    return "; ".join(problems), kept


NO_LONGER_DISCRIMINATES = "the repaired test no longer tells a working product from a broken one"


def _production_since(wb: Workbench, ubase: str) -> list[str]:
    """The source files (any language) the unit added or changed since its base, tests left out: what an end-to-end test
    is run against when the product is put back."""
    done = wb.git.run("diff", "--name-only", "--no-renames", "--diff-filter=AM", ubase, "HEAD", check=False)
    suffixes = tuple(CODE_SUFFIXES)
    return sorted(p for p in done.stdout.splitlines() if p.endswith(suffixes) and not _is_test_path(wb, p))


def _e2e_base_proof(
    wb: Workbench, task: Task, base: str, ubase: str, ids: Sequence[str], keep: Collection[str]
) -> tuple[dict[str, str], dict[str, str]]:
    """The e2e counterpart of the zero-value and base runs: the unit's production code is swapped back to its base, the
    product is built and the e2e gate runs; a repaired browser test is proved when it fails there by an assertion (an
    error, or a pass, proves nothing). Returns (test -> `base`, test -> why it is not proved). What the runs write is
    put away, and the swap is undone, whatever happens."""
    paths = _production_since(wb, ubase)
    if not paths:
        return {}, dict.fromkeys(
            ids, "the unit changed no production code, so there is nothing to put back and run it against"
        )
    before = _tree_state(wb)
    try:
        with red_code_in_place(wb, ubase, paths, where="e2e repair proof"):
            built = run_build_only(wb)
            if not built.ok:
                return {}, dict.fromkeys(ids, f"gates.build failed against the base code: {built.findings[0].detail}")
            try:
                run = run_e2e(wb, name="e2e-repair-base", must_contain=list(ids))
            except ServerNotReady:
                return {}, dict.fromkeys(ids, "the e2e server was not ready against the base code")
    finally:
        _drop_gate_output(wb, task, base, before, keep)
    report = run.gate.report
    proved: dict[str, str] = {}
    why: dict[str, str] = {}
    for tid in ids:
        case = report.tests.get(tid) if report is not None else None
        if case is None:
            why[tid] = "the run against the base code did not report it"
        elif case.status in ("failed", "error") and case.failure_kind == "assertion":
            proved[tid] = "base"
        elif case.status in ("failed", "error"):
            why[tid] = "against the base code it fails by an error, not by an assertion"
        else:
            why[tid] = "it passes against the base code"
    return proved, why


def _repair_proof(
    wb: Workbench, task: Task, base: str, scope: RepairScope, report: TestReport | None, keep: Collection[str]
) -> tuple[str, dict[str, str], list[str]]:
    """The repaired tests are proved again, the way a test nobody proved is (`discriminate_extra`): a repaired test
    whose body no longer looks at the answer would otherwise keep the red proof of the test it replaced. A unit-gate
    test must fail by an assertion when the project's functions answer their zero value (failing against the base
    code alone is not enough: that could be a test written for what the base happens to answer); an e2e test must
    fail by an assertion against the unit base's production code (`_e2e_base_proof`). Returns (why the attempt fails,
    "" when it does not; test -> how it was proved; the gate runs the proofs made, by name: `ExtraRun.made` for a
    unit-gate test, `e2e-repair-base` for an e2e one, which the question names as its evidence)."""
    ubase = unit_base(wb)
    if ubase is None:
        return f"{NO_LONGER_DISCRIMINATES}: the unit's base cannot be found, so nothing can be run against it", {}, []
    proved: dict[str, str] = {}
    why: dict[str, str] = {}
    runs: list[str] = []
    if unit_ids := sorted(i for i, t in scope.tests.items() if t.gate == "test"):
        outcome = discriminate_extra(wb, unit_ids, ubase, real=report)
        runs += outcome.made
        proved |= {i: v for i in unit_ids if (v := outcome.accepted.get(i)) == PROOF_ZERO_VALUE}
        for tid in unit_ids:
            if tid in outcome.accepted and tid not in proved:  # `base` only: not enough for a unit test
                why[tid] = (
                    "it fails only against the base code; it must also fail when the product answers its zero values"
                )
            elif tid not in proved:
                why[tid] = (
                    outcome.inconclusive.get(tid)
                    or outcome.reasons.get(tid)
                    or "it passes when the product answers its zero values and against the base code"
                )
    if e2e_ids := sorted(i for i, t in scope.tests.items() if t.gate == "e2e"):
        got, missing = _e2e_base_proof(wb, task, base, ubase, e2e_ids, keep)
        proved |= got
        why |= missing
        runs += ["e2e-repair-base"] * bool(got)  # a run took place when a test was reported by it
    if why:
        listed = "; ".join(f"{tid} ({why[tid]})" for tid in sorted(why)[:MAX_LISTED])
        return f"{NO_LONGER_DISCRIMINATES}: {listed}", proved, runs
    return "", proved, runs


def _repair_proposal(
    wb: Workbench,
    task: Task,
    scope: RepairScope,
    tests: Sequence[RepairTest],
    proved: Mapping[str, str],
    runs: Sequence[str],
    result: ImplementerResult,
) -> HeldCheck | str:
    """The held step of a repair that passed every check (design D2, D3): captured while the edit is in the work tree
    (the caller discards it), with each repaired test as the question shows it and the blob of every changed file
    before and after, from a temporary index. Or why the proposal cannot be shown exactly: then the attempt fails."""
    held = HeldCheck(
        task.key, "green", "repair", (), tuple(sorted(t.id for t in tests)),
        "the repair passed its checks and waits for a person",
        runs=tuple(runs),
    )  # fmt: skip
    held = capture(wb, held, result)
    assert held.patch is not None
    blobs = repair_blobs(wb, held.patch, scope.files)
    if isinstance(blobs, str):
        return blobs
    # the decision is made on the uncut saved patch, never on what the question shows: a shown line is redacted and then
    # cut at `MAX_LINE_CHARS`, and a cut can take a redaction mark away with the lines the redaction hid
    try:
        patch_text = held.patch.decode("utf-8")
    except UnicodeDecodeError:
        return "the edit is not UTF-8 text"
    if wb.redactor.redact_text(patch_text) != patch_text:
        return "the edit holds text the question would redact"
    if (longest := max(map(len, text_lines(patch_text)), default=0)) > MAX_LINE_CHARS:
        return f"a line of the edit has {longest} characters, more than a question shows ({MAX_LINE_CHARS})"
    shown = tuple(
        RepairedTest(t.id, f"{t.path}::{t.name}", t.kind, t.gate, next(iter(text_lines(t.message)), ""),
                     proved.get(t.id, ""))
        for t in sorted(tests, key=lambda t: t.id)
    )  # fmt: skip
    held = replace(held, repaired=shown, blobs=blobs)
    # the question file redacts the whole Context at once: a shape that opens in one part (a failure line, one file's
    # diff) and closes in another would hide what lies between, though no file alone changes under the redaction
    question = held_question(held, {}, "")
    rendered = (question.title, question.context)
    if any(wb.redactor.redact_text(text) != text for text in rendered):
        return "the question holds text that its redaction would hide once its parts are read together"
    # the parts are redacted as they are made (`capture`), in an order that is neither file's: a diff puts an added
    # line before a removed one, so an opener added above a closer the edit removes hides the lines between from a
    # person with no change under any check above. A repair question shows nothing redacted, or it is not offered
    if any("[REDACTED" in text for text in rendered):
        return "the question shows a redaction mark: part of what a person would read is hidden"
    return held


def _repair_drift(wb: Workbench, task: Task, base: str, kept: Mapping[str, str]) -> str:
    """Why the replayed repair is not the edit a person accepted, or "" (design D5, SCN-IMP-478). The changed test files
    must be the paths the raise recorded in `repair_blobs`; for each, the blob at the step base is the recorded
    `before` and the blob of the work-tree file the recorded `after`. Another commit of the unit may have changed a
    repaired file after the hold, and the saved patch can still apply to it. The work-tree blob is hashed as `capture`
    and `expected_state` produce theirs (no line-ending conversion), so a CRLF file is no difference."""
    head = "a repaired file changed since a person accepted the edit: "
    recorded = recorded_repair_blobs(wb, task.key, wb.replay_question or "")
    if recorded is None:
        return f"{head}the question {wb.replay_question} records no blobs of the repaired files to compare with"
    if differing := sorted(set(recorded) ^ set(kept)):
        return f"{head}{differing[0]}"
    plain = (("core.autocrlf", "false"), ("core.safecrlf", "false"))
    for path, (before, after) in sorted(recorded.items()):
        try:
            if (wb.worktree / path).is_symlink():
                return f"{head}{path}"
            out = wb.git.run_bytes("ls-tree", "-z", base, "--", f":(literal){path}").partition(b"\t")[0].split()
            work = wb.git.run("hash-object", "--", path, config=plain).stdout.strip()
        except (GitError, OSError):
            return f"{head}{path}"
        if len(out) != 3 or out[2].decode() != before or work != after:
            return f"{head}{path}"
    return ""


def _run_repair(
    wb: Workbench, task: Task, findings: Sequence[str], *, attempt: int, previous_failure: str | None
) -> GreenOutcome:
    """The repair chore (L4-IMP-091): one agent step that may change only the definitions of the unit's own new tests
    that failed with an error of their own, and add imports. Product code and every other file are frozen: a change to
    any of them is put back and fails the attempt. The structural rules (`check_repair`) hold, then the gate the tests
    failed in must pass them: the test gate with them as must-pass, and the build and the e2e gate for a browser test.
    The result is a proposal, not a commit (design D2): an agent's step that passes every check is saved as a held step
    and one `repair` question blocks the task; only a person's `accept` applies it. The next run replays the saved edit
    with no agent, runs every check on it again and commits it with `L4-TDD: exempt` and the ledger
    `task.repaired{task, files, tests, question, patch_sha256, ...}`; a replayed step never holds again."""
    base = wb.head()
    scope = _repair_scope(wb, findings)
    if isinstance(scope, str):
        return GreenOutcome("failed", scope)  # before any run: the marker is not the proof
    base_report = baseline(wb, base, task=task.key)
    run_setup(wb)
    static_baseline(wb, base)
    ci_steps = reproduce_ci_steps(wb, base, findings)
    repairing = set(scope.files)
    frozen = manifest_at_head(
        wb.git,
        base,
        [p for p in proved_test_files(wb) if p not in repairing],
        support_globs=wb.cfg.tdd.test_support_globs,
    )
    ci_job = chore_ci_job(_ledger_events(wb), findings)
    step = step_or_replay(
        wb, "single", task, attempt, previous_failure, ci_job=ci_job,
        repair=[_repair_line(t) for _, t in sorted(scope.tests.items())],
    )  # fmt: skip
    if step.kind != "ok":
        wb.discard_changes()
        if step.kind == "held":
            assert step.held is not None
            return GreenOutcome("held", held=step.held)
        if step.kind == "blocked":
            assert step.result is not None
            return GreenOutcome(
                "blocked", questions=step.result.questions, summary=step.blocked_summary, clauses=step.clauses
            )
        return GreenOutcome("failed", step.reason, excerpt=step.excerpt)
    reason, kept = _repair_review(wb, base, scope)
    if reason:
        wb.discard_changes()
        return GreenOutcome("failed", reason)
    put_back = restore_frozen(wb.git, frozen, events=wb, excludes=wb.excludes, phase="single")
    put_back += freeze_test_paths(wb, task, base, keep=kept, phase="single")
    release_replay(wb, put_back)
    run_setup(wb)
    arm_replay_guard(wb)  # a replayed step commits exactly its saved patch
    extra_env = fix_gate_env(wb)
    mark = wb.mark_tested() if extra_env is None else None
    snapshot = _tree_state(wb)
    gate = wb.run_gate("test", wb.cfg.gates.test.command, reports=wb.cfg.gates.test.reports, extra_env=extra_env)
    stuck = restore_replay(wb, "test run")
    must_pass = [t.id for t in scope.tests.values() if t.gate == "test"]
    reason, named = green_failures(base_report, must_pass, gate)
    excerpt = excerpter(wb)(gate.report, named) if reason and named and gate.report is not None else ""
    if not reason and scope.e2e is not None:
        reason, excerpt = _e2e_chore_reason(wb, task, base, scope.e2e, kept)
        stuck = stuck or restore_replay(wb, "e2e run")
    proved: dict[str, str] = {}
    proof_runs: list[str] = []
    if not reason:  # the repaired tests must still tell a working product from a broken one
        reason, proved, proof_runs = _repair_proof(wb, task, base, scope, gate.report, kept)
        stuck = stuck or restore_replay(wb, "repair proof runs")
    after_gates = _tree_state(wb)
    rewritten = [p for p in kept if after_gates.get(p, ("",))[0] not in (snapshot.get(p, ("",))[0], "")]
    _drop_gate_output(wb, task, base, snapshot, kept)  # a run is not part of the chore: put away what it wrote
    if not reason and rewritten:
        reason = f"the gate run changed the repaired test file ({_list(rewritten)}): the harness put it back"
    if not reason and {p for p in wb.changed_files() if not _reusable_change(wb, p)} != set(kept):
        reason = "the files changed after the gates are not the repaired tests' files alone"
    if not reason and _repair_review(wb, base, scope) != ("", kept):
        reason = "the repaired test file is not what the structural check accepted"
    reason = reason or worse_static_gates(wb, base, "green") or ci_steps_reason(wb, ci_steps)
    reason = reason or stuck or restore_replay(wb, "before the commit")
    reason = stop_on_unsafe(wb) or reason or outside_links_reason(wb, base, "single")
    if reason:
        wb.discard_changes()
        return GreenOutcome("failed", reason, excerpt=excerpt)
    tests = sorted(t for t in scope.tests.values() if t.path in kept)
    if wb.replay_question is None:  # an agent's step: a person decides before it is committed (D2)
        assert step.result is not None
        runs = ["test", *(["e2e-chore"] if scope.e2e is not None else []), *proof_runs]  # those that took place
        proposal = _repair_proposal(wb, task, scope, tests, proved, runs, step.result)
        wb.discard_changes()
        if isinstance(proposal, str):
            return GreenOutcome("failed", f"the repair could not be saved for a person to review: {proposal}")
        return GreenOutcome("held", held=proposal)
    if reason := _repair_drift(wb, task, base, kept):  # the edit a person read is the edit that is committed
        wb.discard_changes()
        return GreenOutcome("failed", reason)
    wb.emit(
        "task.repaired",
        task=task.key,
        base=base,
        files=sorted(kept),
        proved={t.id: proved[t.id] for t in tests if t.id in proved},
        sha10={path: digest[:10] for path, digest in sorted(kept.items())},
        tests=[f"{t.path}::{t.name}" for t in tests],
        ids=[t.id for t in tests],
        question=wb.replay_question,
        patch_sha256=wb.replay_patch_sha256,
    )  # before the commit: the ledger travels inside it (the verifier reads the files from it)
    wb.provider.set_marker(wb.ref, task.key, Marker.DONE)
    parents = tick_completed_parents(wb.provider, wb.ref)
    sha = wb.commit(
        f"fix({wb.ref.name}): {task.title} [skip ci]", task=task.key, attempt=attempt, phase="single", tdd="exempt",
        exact_bytes=True,
    )  # fmt: skip
    assert step.result is not None
    wb.keep_tested(mark, gate.report, sha)
    wb.emit("task.tdd_exempt", task=task.key, sha=sha, kind="harness", finding=findings[0], findings=list(findings))
    wb.emit(
        "task.done", task=task.key, sha=sha, parents=parents, notes="", tdd="exempt",
        suppressions=_suppressions(step.result),
    )  # fmt: skip
    # the saved result's notes are not what the person read: the judge sees none (D5). Its suppressions are: the
    # question shows each, and the verifier reports a suppression comment that no result declared
    wb.push()
    return GreenOutcome("ok", sha=sha)


@dataclass
class _E2eFound:
    """What the e2e gate did for a test chore's step, for the text of `no tests added` (L4-IMP-109)."""

    configured: bool = False
    written: bool = False  # the step kept a browser test
    skipped: str = ""  # why the run was skipped (`_e2e_skip_reason`)
    ran: bool = False
    unseen: tuple[str, ...] = ()


def _one_line(command: str, limit: int = 120) -> str:
    return " ".join(command.split())[:limit]


def _no_tests_text(wb: Workbench, kept: Sequence[str], e2e: _E2eFound) -> str:
    """L4-IMP-109: `no tests added` and what each gate found, joined by `; `, so the next attempt (and a person) can
    see which gate was read."""
    clauses = [] if kept else ["this step kept no new test file and appended no test"]
    clauses.append(f"the test gate ({_one_line(wb.cfg.gates.test.command)}) reports no new passing test")
    directory = e2e_test_dir(wb.cfg.gates.e2e, wb.worktree).rstrip("/")
    if not e2e.configured:
        if any(p.startswith(f"{E2E_TEST_DIR}/") for p in kept):
            clauses.append("the e2e gate is not configured, so a browser test does not count")
    elif e2e.skipped:
        clauses.append(f"the e2e gate did not run: {e2e.skipped}")
    elif not e2e.ran:
        clauses.append(f"this step kept no browser test under {directory}/, so the e2e gate did not run")
    else:
        clauses.append(
            f"the e2e gate ({_one_line(wb.cfg.gates.e2e.command)}) reports none of this step's browser tests as "
            f"passed: {_list(list(e2e.unseen))}"
        )
    return "no tests added: " + "; ".join(clauses)


def _retake_edit_text(tampered: Sequence[str]) -> str:
    """L4-IMP-111: a retake whose edits of existing test files were put back is not done: the item may still lack the
    check the edit was to add. The earlier take's test files may not be edited (D9), so the check goes in a new file."""
    return (
        f"the edit of {_list(sorted(tampered))} was put back: a test file of an earlier take may not be edited, and "
        "the item may still lack a check. Add the missing check as new tests, with new names, in a new test file"
    )


BROWSER_ONLY = (
    "the discrimination runs use the unit gate, which does not run browser tests: these browser tests passed in the "
    "e2e gate, and the harness cannot check that they fail when the code is wrong"
)


def _browser_only_check(wb: Workbench, task: Task, browser: Sequence[str]) -> tuple[list[str], str, HeldCheck | None]:
    """L4-IMP-110: a test chore that cites a criterion and added browser tests only. No run can reach them, so the
    chore is held with a harness question as an inconclusive check is (L4-IMP-063), and the question names no run.
    With no unit base the chore is accepted, as `_discriminating_tests` accepts it: the verifier still decides."""
    if unit_base(wb) is None:
        return [], "", None
    return [], "", HeldCheck(task.key, "green", "tests", (), tuple(sorted(browser)), BROWSER_ONLY, ())


def run_single(
    wb: Workbench,
    task: Task,
    findings: Sequence[str],
    *,
    attempt: int,
    previous_failure: str | None = None,
    kind: Literal["fix", "tests", "refactor", "repair"] = "fix",
    retake: bool = False,
) -> GreenOutcome:
    """A `[chore]` task of a fix unit (D8): one agent step with no red phase, for a finding that names no criterion.
    The checks are green's with an empty must-pass list: nothing that passed at the base may fail, no new failure
    appears, and the static gates that passed still pass. The commit carries `L4-TDD: exempt`, and the ledger says
    the harness exempted it (`task.tdd_exempt`), so the TDD history of the verifier skips it.
    `kind="tests"` (M1.11 W5): the chore of a rejected coverage hold adds tests. `single_tests.md` is its prompt, new
    test files and tests appended to the unit's own files are kept (`review_test_chore`), a change to anything else that
    is no test file fails the attempt, at least one new test must pass, and `task.tests_added` records them.
    `kind="refactor"` (L4-FBK-005, D5): a feedback task that changes structure and keeps behaviour. Whatever the step
    changed under the test or test-support globs is put back (`guard.restored`), at least one other file must change,
    and the gates then run against the original tests, which is the proof that behaviour is the same.
    `retake` (review #8 follow-up): every feedback item of the task was taken into an earlier fix unit (the marker's
    `retakes`), and the judge left it out of its reply or its reply was discarded, so the work may be done already. A
    refactor that changes no non-test file, or a test chore that adds no passing test, then completes the task with
    nothing committed but its tick (`_already_done`); a first take keeps failing (`nothing changed`, `no tests added`).
    `kind="repair"` (own-test-repair, L4-IMP-091): see `_run_repair`; a plain fix chore never changes a test file.
    M1: the failing tests of the finding as must-pass ids."""
    if kind == "repair":
        return _run_repair(wb, task, findings, attempt=attempt, previous_failure=previous_failure)
    base = wb.head()
    base_report = baseline(wb, base, task=task.key)
    run_setup(wb)
    static_baseline(wb, base)
    ci_steps = reproduce_ci_steps(wb, base, findings)
    frozen = manifest_at_head(wb.git, base, proved_test_files(wb), support_globs=wb.cfg.tdd.test_support_globs)
    adds_tests = kind == "tests"
    own_tests = proved_test_files(wb) if adds_tests else []
    ci_job = chore_ci_job(_ledger_events(wb), findings)
    e2e_scope = _e2e_chore_scope(wb, findings) if kind == "fix" else None
    guard_notes_before = len(wb.guard_notes)
    failing = fix_failure_text(wb, findings) if kind == "fix" else ""  # L4-IMP-102: read once, before the step
    step = step_or_replay(
        wb,
        "single",
        task,
        attempt,
        previous_failure,
        adds_tests=adds_tests,
        ci_job=ci_job,
        failing=failing,
        retake_tests=retake,
    )
    if step.kind != "ok":
        wb.discard_changes()
        if step.kind == "held":
            assert step.held is not None
            return GreenOutcome("held", held=step.held)
        if step.kind == "blocked":
            assert step.result is not None
            return GreenOutcome(
                "blocked", questions=step.result.questions, summary=step.blocked_summary, clauses=step.clauses
            )
        return GreenOutcome("failed", step.reason, excerpt=step.excerpt)
    kept: list[str] = []
    tampered: list[str] = []
    if adds_tests:
        review = review_test_chore(wb, base, own_tests)
        if review.non_test:
            wb.discard_changes()
            shown = ", ".join(sorted(review.non_test)[:MAX_LISTED])
            return GreenOutcome("failed", f"a test chore may add tests only: it changed non-test files: {shown}")
        kept, tampered = review.kept, review.tampered
        release_replay(wb, review.restored)
    elif kind == "refactor" and not _freeze_refactor(wb, task, base):
        wb.discard_changes()
        if retake:
            return _already_done(wb, task, findings, attempt)
        return GreenOutcome("failed", "nothing changed")
    else:  # a chore has no red phase: the tests that carry the family's proofs are put back, as green does for its own
        put_back = restore_frozen(wb.git, frozen, events=wb, excludes=wb.excludes, phase="single")
        put_back += freeze_test_paths(wb, task, base, phase="single")
        release_replay(wb, put_back)
        # what the guards put back in this attempt: the test-path freeze above and any other guard of the step (a
        # protected path, a runner config), which wrote a `guard.*` note of its own
        undone = {*put_back, *(n.path for n in wb.guard_notes[guard_notes_before:])}
        others = [p for p in wb.changed_files() if p not in undone and not _reusable_change(wb, p)]
        if undone and not others and ci_job is None:  # a CI job's chore keeps its rule: it is committed (D11, D12)
            wb.discard_changes()
            if retake:
                return _already_done(wb, task, findings, attempt)
            return GreenOutcome("failed", f"nothing changed: the guard put back every edit ({_list(sorted(undone))})")
    run_setup(wb)
    arm_replay_guard(wb)  # a replayed step commits exactly its saved patch
    extra_env = fix_gate_env(wb)
    mark = wb.mark_tested() if extra_env is None else None  # the tree the gate tests: taken before it can write (D1)
    reset = tree_before(wb)  # right before run 1: the tree a re-run starts from (L4-IMP-105)
    gate = wb.run_gate("test", wb.cfg.gates.test.command, reports=wb.cfg.gates.test.reports, extra_env=extra_env)
    stuck = restore_replay(wb, "test run")
    why = green_failures(base_report, [], gate)
    suffix = ""
    if why[0] and why.regressed:  # the regression is the attempt's only reason
        again = recheck_step(
            wb, task=task.key, phase="single", attempt=attempt, run_1=gate, regressed=why.regressed, red_tests=(),
            reset=reset, extra_env=extra_env, guard=lambda: restore_replay(wb, "test re-run"),
        )  # fmt: skip
        if again is not None:
            stuck = stuck or again.guard
            suffix = again.suffix
            if again.report is not None:  # judged again on the merged report
                gate = replace(gate, report=again.report)
                why = green_failures(base_report, [], gate)
    reason, named = why
    if reason:
        reason += suffix
    excerpt = excerpter(wb)(gate.report, named) if reason and named and gate.report is not None else ""
    if not reason and e2e_scope is not None:  # a browser-test finding: the unit gate cannot see its tests (L4-IMP-090)
        reason, excerpt = _e2e_chore_reason(wb, task, base, e2e_scope)
        stuck = stuck or restore_replay(wb, "e2e run")
    chore_e2e = TaskE2e()
    e2e_found = _E2eFound()
    if adds_tests and not reason and gate.report is not None:  # L4-IMP-108: the browser tests this step kept
        e2e_found.configured = e2e_configured(wb.cfg)
        if e2e_found.configured:
            kept_here = set(kept)
            browser = tuple(t for t in task_browser_tests(wb, base, None) if t[0] in kept_here)
            e2e_found.written = bool(browser)
            if browser and not (browser := _runnable_browser_tests(wb, task, "single", browser, gate.report.tests)):
                e2e_found.skipped = _e2e_skip_reason(wb, gate.report.tests)
            if browser:
                chore_e2e = _chore_browser_tests(wb, task, base, browser)
                reason, excerpt = chore_e2e.reason, chore_e2e.excerpt
                stuck = stuck or restore_replay(wb, "e2e run")
                e2e_found.ran = True
                e2e_found.unseen = chore_e2e.unseen
    added_unit = (
        sorted(i for i in new_test_ids(base_report, gate.report) if gate.report.tests[i].status == "passed")
        if adds_tests and gate.report is not None
        else []
    )
    added_e2e = sorted(chore_e2e.passed)
    added = [*added_unit, *added_e2e]
    if adds_tests and not reason and not added:
        if retake and not kept and tampered:  # L4-IMP-111: an edit put back is a check the item still lacks
            reason = _retake_edit_text(tampered)
        elif retake and not kept:  # a retake that kept a test file no gate counted is not discarded, ticked
            wb.discard_changes()
            return _already_done(wb, task, findings, attempt)
        else:
            reason = _no_tests_text(wb, kept, e2e_found)
    elif adds_tests and not reason and attempt == 1 and (decided := decision_calling_code_wrong(wb, findings)):
        # the chore may not change the code, so tests that all pass against code the decision calls wrong assert what
        # the code does now (F1, MF-7); told once, the agent may explain in its notes, and the gate judges attempt 2
        reason = (
            f"these tests pass against the committed code, and the decision {decided[0]} says that code is wrong: "
            "this test asserts what the code does now; the decision above says otherwise. Add the test that asserts "
            "the decision (it fails now) and report status blocked with one question of kind technical that names "
            "that test and the decision, or say in notes_for_verifier why the decision does not apply to these tests."
        )
    if adds_tests and not reason and added and gate.report is not None:  # L4-VER-052: before the discrimination runs
        reason = over_cap_text(
            {**{i: gate.report.tests[i] for i in added_unit}, **chore_e2e.passed},
            cap_universe(wb.provider, {c.id for c in wb.provider.criteria(wb.ref)}),
            wb.cfg.verifier.max_criteria_per_test,
        )
    reason = reason or worse_static_gates(wb, base, "green") or ci_steps_reason(wb, ci_steps)
    discriminating: list[str] | None = None
    if adds_tests and not reason and added and CRITERION_IN_TITLE.search(task.title):
        if added_unit:  # the runs use the unit gate: a browser test is not in their reports (L4-IMP-110)
            discriminating, reason, held = _discriminating_tests(wb, added_unit, task)
        else:
            discriminating, reason, held = _browser_only_check(wb, task, added_e2e)
        stuck = stuck or restore_replay(wb, "discrimination runs")
        if held is not None and (unsafe := stop_on_unsafe(wb)):  # a planted link or a failed restore wins over a hold
            held, reason = None, unsafe
        if held is not None:
            overrides = {t: o for t, o in accepted_overrides(wb, task.key, "tests").items() if t in held.tests}
            open_ = sorted(t for t in held.tests if t not in overrides)
            if open_:
                assert step.result is not None
                kept = capture(wb, held.only(open_), step.result)  # before the discard: an accept replays this step
                wb.discard_changes()
                return GreenOutcome("held", held=kept)
            _accept(wb, task, "tests", overrides, key="tests")
            discriminating = sorted(held.tests)
    reason = reason or stuck or restore_replay(wb, "before the commit")
    reason = stop_on_unsafe(wb) or reason or outside_links_reason(wb, base, "single")
    if reason:
        wb.discard_changes()
        return GreenOutcome("failed", reason, excerpt=excerpt)
    if adds_tests:  # before the commit, like `task.red_ok`: the commit carries the record the verifier reads (W6)
        proof = {} if discriminating is None else {"discriminating": discriminating}
        browser_proof = {"e2e_tests": added_e2e} if added_e2e else {}
        wb.emit("task.tests_added", task=task.key, files=sorted(kept), tests=added_unit, **browser_proof, **proof)
    wb.provider.set_marker(wb.ref, task.key, Marker.DONE)
    parents = tick_completed_parents(wb.provider, wb.ref)
    sha = wb.commit(
        f"fix({wb.ref.name}): {task.title} [skip ci]", task=task.key, attempt=attempt, phase="single", tdd="exempt"
    )
    assert step.result is not None
    wb.keep_tested(mark, gate.report, sha)  # L4-IMP-088
    wb.emit("task.tdd_exempt", task=task.key, sha=sha, kind="harness", finding=findings[0], findings=list(findings))
    wb.emit(
        "task.done", task=task.key, sha=sha, parents=parents, notes=step.result.notes_for_verifier, tdd="exempt",
        suppressions=_suppressions(step.result), **recorded_entries(wb, task, step.result.unasserted),
    )  # fmt: skip
    wb.push()
    return GreenOutcome("ok", sha=sha)
