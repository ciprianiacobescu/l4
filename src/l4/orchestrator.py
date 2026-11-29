"""The orchestrator (SPEC 12.0) and `l4 run` (implementer-tdd-loop D8).

`Orchestrator.run_unit` is the only code that changes a unit's phase, always through `l4.state.lifecycle.transition`,
which does not update `UnitState`: the state is folded from the ledger again after every transition. A run that has
nothing more to do ends with the exit code of the edge it took, or with these decisions where the lifecycle table
has none:
- `implemented` and no `verify` hook: exit 0. SPEC 12.0 gives `implementing -> implemented` no exit code and 2.2
  calls exit 0 "done or nothing to do"; the unit waits for the verifier (M1: verifier 1.20) and `l4 plan` still
  reports `verify` for it.
- `verified` and no `handoff` hook, or a hook that returns False (no forge credential): exit 0, for the same reason.
- a unit that has no tasks, or a repository with no test gate: exit 14 (rejected), no phase change (M1:
  state-vcs-locks 1.20 adds the `intake -> rejected` edge, implementer-tdd-loop 1.6/1.7 the full intake).
- `halted` and `escalated` units: exit 13 with a message; a rerun cannot move them. A `halted` unit goes back with
  `l4 resume` (`l4.state.resume`); an `escalated` one the same way, with `--extend-fix-rounds N` when its fix rounds are
  used up (M1.13).
- `fixing` units run the open fix unit's tasks (`hooks.fix`) in the same run, then go back to `verifying`; a FAIL
  (`verifying -> fixing`) continues into the fix loop in the same run when the hook exists (D2), and a PASS with
  convertible minor findings does the same before the hand-off. `l4 verify` has no fix hook and stops with exit 10.
Questions: a task that reports blocked raises its questions, and the unit goes to `clarifying` when a clarify hook
exists (and `clarifier.enabled` is not false), else to `awaiting_human` (exit 11). While questions are open, the
other tasks still run; when none is eligible the unit waits for a human. A unit in `awaiting_human` re-enters
`implementing` only when the committed answers free at least one task (`Clarifier.reenter` runs at the start of
every run and records what is new); `--unit` does not force it.
A human edits the Status in a question's section, not in the index table: `Clarifier.reenter` rewrites the stale rows
and the run commits them (`docs(<unit>): questions index [skip ci]`), before verification only.
After the hand-off commit H the unit branch stays at H: the run's remaining lines (`pr.updated`, `in_review`,
`lock.released`, `run.finished`) and every later run's go to `ledger-pending/<run-id>.jsonl` in a commit of the unit's
lock ref (`l4.state.pending`), and every fold reads the branch plus those files (M1.1 lines 27-29).
Intake lint (L4-ODD-004): at the start of every run, before any agent or probe, scenarios with the same WHEN and a
different THEN become `ambiguous` questions that block the pending tasks (`l4.gates.odd`).
M1: implementer-tdd-loop 1.6 ODD intake (the rest of it), 1.22/1.23 step keys and reconcile, 1.24 budgets,
1.25 exemptions.
"""

import contextlib
import json
import logging
import math
import sys
import tempfile
import threading
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from l4 import cancel, deadline
from l4 import services as services_module
from l4.accepted import ACCEPTED_FILE, ACCEPTED_SCHEMA
from l4.agents.base import STALL_KINDS, AgentAdapter, LimitSignal, RunResult
from l4.agents.factory import RoleUnavailable, Selected, SelectionRequest
from l4.availability.cooldown import iso_utc
from l4.availability.errors import WaitingCapacity
from l4.availability.fallback import Constraint, minute_stamp
from l4.ci.budget import job_budget, job_timeout, raise_fix, read_workflow, shortens_job, too_short
from l4.ci.detect import in_ci_job
from l4.ci.pin_guard import stale_pin_stop
from l4.ci.relay import default_copy_warning, early_pin_stop, late_label
from l4.ci.resume_label import halted_section
from l4.ci.step_summary import step_summary_for
from l4.clarifier.clarifier import Clarifier, Reentry, awaiting_section, clarified_ids, commit_questions
from l4.config.defaults import cache_root
from l4.config.preflight import preflight_run_config
from l4.config.redaction import load_app_config
from l4.config.schema import L4Config, Profile, duration_seconds
from l4.context import AppContext
from l4.exitcodes import CI_ALLOWED, ExitCode, L4Exit, classify_exception, most_severe
from l4.follow_up import FollowUpMade, perform_follow_ups
from l4.forge.base import ForgeUnavailable, fetch_auth_config, make_forge
from l4.forge.pushfail import PushFailed, explain_push_failure, push_platform
from l4.forge.urls import app_forge_urls, origin_url
from l4.fsutil import UnsafeFile, atomic_write_bytes, read_regular_file, reject_symlinks
from l4.gates.odd import raise_open_questions, raise_scenario_questions, scenario_conflicts
from l4.implementer.held_patch import NearPass
from l4.implementer.loop import EscalationRequest, run_task, spent_constraint, stall_plan_for, used_constraint
from l4.implementer.reopen import reopen_for_changed_requirements
from l4.implementer.tasks import (
    open_blocking_questions,
    questions_hold,
    required,
    select_next_step,
    tick_completed_parents,
    unselectable,
)
from l4.implementer.tdd import BaselineFailed, PlantedLink, RoleLimit
from l4.implementer.workbench import PreviousAttempt, Workbench, make_workbench
from l4.outcome import CommandResult, TaskCounts, UnitOutcome
from l4.planner import facts_of, next_action
from l4.progress import ProgressTrace, artefacts_note, log_artefacts, project_web_url
from l4.provision.readiness import platform_of, provider_steps, steps_for
from l4.sandbox.env import gate_ci_env, refused_ci_env
from l4.sandbox.select import sandbox_refusal
from l4.services import H_PUSHED, ForgeHook, HookContext, Hooks, MirrorHook, Services, build_services
from l4.specs.base import (
    Framework,
    OpenSpecUnavailable,
    SpecError,
    SpecProvider,
    UnitRef,
    UnknownUnit,
    ValidationReport,
)
from l4.specs.criteria import base_criteria, replaced_requirements
from l4.specs.detect import require_framework
from l4.specs.harness_merge import follow_up_feedback_rel, harness_resolvers
from l4.specs.openspec import intake_errors, purpose_issues
from l4.specs.providers import providers_for
from l4.specs.questions import QUESTIONS_FILENAME, QuestionsFile, blocked_tasks, question_titles
from l4.state.breaker import LIMIT as VERIFIER_ERROR_LIMIT
from l4.state.breaker import consecutive_verifier_errors
from l4.state.budget import FEEDBACK_ROUNDS_EXHAUSTED, VERIFIER_ERRORS, feedback_rounds_exhausted, fix_rounds_exhausted
from l4.state.environment import run_environment
from l4.state.fold import UnitState, fold, recorded_ready
from l4.state.ledger import (
    MAX_LEDGER_FILE_BYTES,
    LedgerClosed,
    LedgerEvent,
    LedgerRead,
    LedgerWriter,
    ledger_path,
    read_ledger,
)
from l4.state.lifecycle import SPEC_EDIT_PHASES, Edge, Phase, Trigger, allowed_edge, transition
from l4.state.next_step import CI_NOT_FIXED, way_out
from l4.state.pending import (
    PendingLedger,
    adopt_legacy,
    failed_push_tail,
    keep_unpublished,
    merge_ledgers,
    read_pending,
    unpublished_files,
)
from l4.state.reconcile import reconcile
from l4.state.review import AfterHandoff, SpecEdit, after_handoff, review_note, review_trigger, spec_edit_since_harness
from l4.state.status import RUN_NEEDS_FORGE_HINT, discover, load_snapshot, refresh_refs
from l4.vcs.authorship import HANDOFF_SUBJECT, handoff_commit
from l4.vcs.git import Git, GitError
from l4.vcs.locks import LocalFileLease, acquire_for_run
from l4.vcs.merge import BaseMergeConflict
from l4.vcs.names import UNPUBLISHED_DIR, UnitNames
from l4.vcs.race import AnswerMerge
from l4.vcs.repokey import normalize_remote, repository_key
from l4.vcs.secretscan import SecretInPush, outgoing_secrets
from l4.vcs.trailers import CommitTrailers
from l4.vcs.worktree import WorktreeManager
from l4.verifier.basemerge import excludes_file
from l4.verifier.fixloop import family_of, record_fix_answers, without_fix_units
from l4.verifier.notes import verdict_section
from l4.verifier.selection import independence_keeper
from l4.verifier.verdicts import legacy_round, verdict_status
from l4.yolo.cycle import (
    PlanStep,
    failed_plan_step,
    fetch_cause,
    record_idle_runs,
    record_rejections,
    record_run_starts,
    record_setup_failures,
    yolo_step,
)
from l4.yolo.forbidden import forbidden_named, tracked_tree
from l4.yolo.testpaths import test_path_named

MAX_EDIT_COMMITS = 10  # commits named in the ledger line of a spec edit
MAX_CLARIFIER_ROUNDS_PER_TASK = 2  # a task that blocks again after this many auto-answers is a human's to unblock

log = logging.getLogger("l4.run")


ACTIONABLE = frozenset({"implement", "clarify", "verify", "hand_off", "delegate"})
# the phases in which the intake lint (L4-ODD-004) still matters: from then on the verifier is the judge
_LINT_PHASES = frozenset({None, Phase.INTAKE, Phase.READY, Phase.IMPLEMENTING, Phase.AWAITING_HUMAN, Phase.CLARIFYING})
# the phases a new unit passes before implementation starts: the only ones in which the strict OpenSpec validation and
# the Purpose rule (L4-ADO-007) reject a unit; one already implementing, waiting for a person or clarifying is not
_OPENSPEC_INTAKE_PHASES = frozenset({None, Phase.INTAKE, Phase.READY})
# the phases after the hand-off commit H: the unit branch stays at H, so what a run writes from here on goes to the
# pending ledger of the lock ref (L4-STA-004)
_AFTER_HAND_OFF = frozenset({Phase.IN_REVIEW, Phase.ARCHIVED, Phase.MERGED})
_NOTHING_TO_DO = frozenset({Phase.ARCHIVED, Phase.MERGED, Phase.ABANDONED})
_NEEDS_A_HUMAN = {
    Phase.HALTED: "halted: a human decides, then `l4 resume --unit ID --reason TEXT`",
    Phase.ESCALATED: "escalated: `l4 resume ... --extend-fix-rounds N` or a member's l4:resume label",
}


def _retry_after(exc: Exception) -> str | None:
    """When the capacity a parked unit waits for is expected back: the end of the earliest cool-down
    (`WaitingCapacity`), or the reset the agent itself reported."""
    moment = getattr(exc, "retry_after", None)
    if moment is None and isinstance(exc, RoleLimit) and exc.result.limit is not None:
        moment = exc.result.limit.resets_at
    return iso_utc(moment) if moment is not None else None


def base_conflict_section(exc: BaseMergeConflict, branch: str) -> str:
    """The sticky note of a unit whose base merge conflicts; `bring_in_base` clears it after the next success."""
    return (
        "### Base merge needed\n\n"
        f"Merging `{exc.base}`@`{exc.base_sha[:10]}` into `{branch}` conflicts in {', '.join(exc.files)}. "
        f"Merge `{exc.base}` into the branch by hand, resolve, push; the next run verifies again. "
        "Every run until then exits 1."
    )


def capacity_section(
    exc: Exception,
    *,
    base: str,
    now: datetime,
    retry_after: str | None,
    platform: str = "gitlab",
    environment: str | None = None,
    profiles: Mapping[str, Profile] | None = None,
) -> str:
    """The sticky note of a unit that parked for capacity (L4-ARC-002; live job 5561: the MR stayed silent): what
    is missing, the human steps for a login, and when the unit comes back. `bring_in_base`'s sibling: the next
    `CAPACITY_RESTORED` clears it, a re-park writes it again."""
    lines = ["### Waiting for capacity", ""]
    unready = exc.unready if isinstance(exc, WaitingCapacity) else ()
    due_now = retry_after is not None and datetime.fromisoformat(retry_after) <= now
    if unready:
        lines.append("No profile of the role could be used:")
        lines.append("")
        for u in unready:
            lines.append(f"- `{u.profile}` ({u.adapter or 'backend'}): {u.step}: {u.reason}")
            if u.step == "auth" and u.adapter:
                profile = (profiles or {}).get(u.profile)  # the profile names its own key (L4-PRV-028)
                steps = (
                    provider_steps(profile, platform=platform, environment=environment) if profile is not None else ()
                ) or steps_for(u.adapter, u.auth, platform=platform, environment=environment)
                lines += [f"  - {step}" for step in steps]
        lines.append("")
    else:
        lines += [f"{str(exc)[:300]}", ""]
    if retry_after is not None and not due_now:
        when = minute_stamp(datetime.fromisoformat(retry_after))
        lines.append(
            f"Capacity is expected back at {when}. The scheduled run resumes the unit after that; without a "
            f"schedule, run a pipeline on `{base}` after {when}."
        )
    else:
        lines.append(
            f"Once that is fixed, run a pipeline on `{base}`, or wait for the scheduled run: the unit "
            "is probed again on every run and resumes at once."
        )
    return "\n".join(lines)


def _sections(section: str | None) -> tuple[str, ...] | None:
    """The mirror's notes for a section; None (no section to show) leaves the sticky note as it is."""
    return (section,) if section else None


@dataclass(frozen=True)
class UnitRunResult:
    outcome: UnitOutcome
    exit_code: ExitCode
    busy: bool = False  # another run holds the unit's lease: skipped, which is not the unit's failure
    # the delegate pass wrote an answer, or its soft deadline cut it: the run asks the forge for the next run on the
    # base branch (L4-DLG-007)
    delegate_answered: bool = False
    # the run did nothing for the unit: no agent step, no gate, no phase change but into a wait (L4-YOLO-014)
    idle: bool = False
    deferred: bool = False  # a step was handed back at the soft deadline (L4-IMP-069): no further unit starts


# a ledger event of a run that did work; a phase change into a wait phase is not one (`is_idle_run`)
_WORK_EVENTS = frozenset({"agent.finished", "gate.finished", "delegate.asked", "budget.cost"})
_WAIT_TARGETS = frozenset({Phase.AWAITING_HUMAN.value, Phase.CLARIFYING.value})


def is_idle_run(events: Sequence[LedgerEvent], run_id: str) -> bool:
    """A run is *idle* for its unit when its ledger holds no `agent.finished` (any role), no `gate.finished` and no
    `phase.changed` other than into `awaiting_human` or `clarifying` (L4-YOLO-014, D12). A delegate call
    (`delegate.asked`) is an agent call that costs money, and so is a clarifier or System One call, which writes only
    `budget.cost`: any `budget.cost` is work too, because the design's reason for the rule is that an idle run spends
    no model cost; for the same reason a `clarifier.result` that is not `unavailable` is work (an unpriced call, a
    Codex profile with no price table, writes no `budget.cost`)."""
    for event in events:
        if event.run_id != run_id:
            continue
        if event.type in _WORK_EVENTS:
            return False
        if event.type == "clarifier.result" and event.data.get("status") != "unavailable":
            return False  # a clarifier call that was made is work, also when it is unpriced (no `budget.cost`)
        if event.type == "phase.changed" and event.data.get("to") not in _WAIT_TARGETS:
            return False
    return True


@dataclass
class RunWaits:
    """What one `l4 run` has waited in place for a cool-down (L4-AVL-011). `run_units` hands the same one to every
    unit, so `availability.wait_in_run_max_total` bounds the run, not each unit. `began`: the run's start on the
    factory's clock, set by its first unit (the job's start when `CI_JOB_STARTED_AT` is unknown)."""

    waited_s: int = 0
    began: datetime | None = None
    started: set[str] = field(default_factory=set)  # the units whose run ledger was opened (`run.started` written)


def _with_constraints(
    selected: Selected, extra: tuple[Constraint, ...], *, drop: tuple[Constraint, ...] = ()
) -> Selected:
    """`selected` whose limit fallback (`Factory.on_limit`) asks again with `extra` added to its constraints and `drop`
    left out. A selection without a request is returned as it is."""
    if selected.request is None:
        return selected
    kept = tuple(c for c in selected.request.constraints if not any(c is gone for gone in drop))
    return replace(selected, request=replace(selected.request, constraints=(*kept, *extra)))


class Orchestrator:
    def __init__(
        self,
        cfg: L4Config,
        services: Services,
        waits: RunWaits | None = None,
        *,
        take_spec_edit: bool = True,
        accepted: tuple[str, tuple[Mapping[str, object], ...]] | None = None,
        activated: tuple[str, str] | None = None,
    ) -> None:
        self.cfg = cfg
        self.services = services
        self._accepted = accepted  # (plan id, the accepted review items of this unit) from the plan step, or None
        self._activated = (
            activated  # (plan id, the unit folder's digest frozen at activation) from the plan step, or None
        )
        self._takes_spec_edit = take_spec_edit  # `l4 verify` leaves a spec edit for the next `l4 run` (review L3)
        self.state: UnitState = UnitState(unit=services.ref.id)
        self._selected: Selected | None = None
        ctx = HookContext(cfg, services, self.push)
        ctx.shared["implementer"] = self._select  # the current profile, also after a mid-run fallback (contract C21)
        self._forge: ForgeHook | None = services.hooks.forge(ctx) if services.hooks.forge else None
        self._mirror: MirrorHook | None = services.hooks.mirror(ctx) if services.hooks.mirror else None
        self._ctx = ctx
        ctx.shared["fall_back"] = self.switch_profile  # for hooks that see a limit themselves (the audit writer)
        ctx.shared["escalate"] = self._escalation_profile  # the fix loop moves a fix unit's task along the chain
        ctx.shared["escalation_ended"] = self._escalation_ended  # ... and clears the task's profile after the task
        ctx.shared["task_veto"] = self._veto_of  # ... and asks a move's veto of a task for a stall's plan (L4-IMP-115)
        ctx.shared["answers_recorded"] = self.answers_recorded  # the fix loop records a fix unit's answers itself
        ctx.shared["job_remaining_s"] = self._job_remaining_s  # the delegate pass asks nothing the deadline would cut
        ctx.shared["idle_run"] = self.idle_run  # a pass in a run that did nothing for the unit asks all that are due
        self._push_failed = False
        self._push_failure = ""  # why, in one line, for the `run.finished` of a tail that could not be pushed
        self.delegate_answered = False  # the delegate pass asks for the next run (L4-DLG-007)
        self._commit_what = "ledger"  # the subject of the final ledger commit: `chore(<unit>): <what> [skip ci]`
        self._start = services.git.rev_parse("HEAD")
        self._branch_start = self._start  # where the run found the branch: the reset target of a secret halt
        self._clarifier = Clarifier(services.ref.path, services.ledger)
        self._reentry: Reentry | None = None
        self._notes: tuple[str, ...] | None = None  # the sticky note's sections for the mirror; None: leave it alone
        self._exit_reason: str | None = None  # one line for `ci map-exit` when the exit code alone says too little
        self._rounds: dict[str, int] = {}  # per task, the times it blocked and went to the clarifier in this run
        self._sent: set[str] = set()  # questions handed to the clarify hook in this run: never handed over twice
        self._waits = waits if waits is not None else RunWaits()  # `availability.wait_in_run_max_total`, run-wide
        if self._waits.began is None:
            self._waits.began = services.factory.now()
        self._previous_attempt: PreviousAttempt | None = None  # set when a limit moved the task to another profile
        self._task_selected: Selected | None = None  # the profile an escalation gave the running task (D4)
        self._task_veto: tuple[str, Constraint] | None = None  # a move's task and its spent veto (L4-IMP-094 D1)
        self._publish_unpublished()
        # what earlier runs wrote after their hand-off commit lives only in the lock ref: without it a unit in
        # review would fold as `verified` and be handed off again
        self._pending = read_pending(services.git, services.names.lock_ref)
        self._refold()

    # --- state ------------------------------------------------------------------------------------------------

    def _ledger(self) -> LedgerRead:
        return merge_ledgers(read_ledger(self.services.ref.path), self._pending)

    def _refold(self) -> UnitState:
        self.state = fold(self._ledger().events, self.services.ref.id)
        self.state.ready_head, self.state.ready_at = recorded_ready(self._pending.events)  # the lock ref only
        return self.state

    def _go(self, trigger: Trigger, **context: object) -> Edge:
        """One `phase.changed`; the state is folded again because `transition()` only appends. An undeclared edge
        raises `IllegalTransition` and writes nothing."""
        edge = transition(self.services.ledger, self.state, trigger, **context)
        self._refold()
        self._sync_mirror()
        return edge

    def _sync_mirror(self) -> None:
        if self._mirror is not None and not cancel.is_cancelled():  # a cancelled run writes nothing to the forge
            self._mirror.sync(self.state.phase, notes=self._notes)

    def push(self) -> None:
        """Fast-forward push of the unit branch with the forge hook's credentials, then the hooks' follow-ups."""
        cancel.check()  # W-D2: a run that was cancelled never pushes, whoever asks
        config = self._forge.push_config if self._forge else ()
        s = self.services
        self._scan_outgoing()
        try:
            s.git.push_branch("origin", s.names.branch, config=config, answers=self._answer_merge())
        except GitError as exc:  # one explained error (exit 3 for a credential problem), never a git traceback
            self._push_failed = True
            error = explain_push_failure(
                exc, branch=s.names.branch, token_env=self.cfg.forge.token_env, environ=s.app.environ,
                redact=s.app.redactor.redact_text, platform=push_platform(self.cfg, s.app.environ, s.git.repo),
            )  # fmt: skip
            self._push_failure = (str(error).splitlines() or [""])[0]
            raise error from None
        if self._forge is not None:
            try:
                self._forge.after_push(self.state.phase)
            except LedgerClosed:  # the first push of a run that halts happens in `close()`, after `ledger.finish`
                log.info("%s: the merge request is open; `pr.updated` is recorded by the next run", s.ref.id)
        self._sync_mirror()

    def _at_hand_off(self) -> bool:
        """HEAD is this unit's hand-off commit H, about to be pushed. H is the merge request's head: it carries no
        skip marker and `pr.ready` names it, so nothing may be merged on top of it."""
        s = self.services
        subject = HANDOFF_SUBJECT.format(name=s.ref.name)
        if s.git.run("log", "-1", "--format=%s", check=False).stdout.strip() != subject:
            return False
        head = s.git.rev_parse("HEAD")
        return head is not None and handoff_commit(s.git, "HEAD", s.ref.name) == head

    def _answer_merge(self) -> AnswerMerge | None:
        """What `Git.push_branch` needs to merge the answers a person pushed to the unit branch since this run last
        pushed it (L4-RACE-001): the merge commit's trailers (a strict harness commit, as the ledger checkpoint's), the
        base merge's resolvers (a `questions.md` conflict is settled per question), the scan of the outgoing commits to
        run again after the merge, and the ledger line of what was merged. None at the hand-off (`_at_hand_off`): the
        push of H is never merged, it fails as a moved branch and the next run hands off again on the answers."""
        if self._at_hand_off():
            return None
        s = self.services
        root = s.worktree.resolve()
        unit_rel = s.ref.path.resolve().relative_to(root).as_posix()
        trailers = CommitTrailers(
            unit=s.ref.id,
            run_id=s.app.run_id,
            iteration=max(self.state.iteration, 1),
            phase=self.state.phase or "intake",
        )
        resolvers = harness_resolvers(
            unit_rel, s.ref.framework, follow_up_feedback=follow_up_feedback_rel(s.ref.path, root)
        )
        return AnswerMerge(
            unit_rel, trailers, resolvers, self._scan_outgoing, self._record_merged,
            keep_dirty=(self._ledger_rel(),), config=(("core.excludesFile", str(excludes_file(s))),),
        )  # fmt: skip

    def _record_merged(self, remote_head: str, commits: int, paths: tuple[str, ...]) -> None:
        """The merge callback: `push.merged`, then the answers the merge brought are recorded (L4-QMD-012). A ledger
        that takes no more events (the final push of `close()`) gets neither line and the merge goes on: the next run's
        start records the answer."""
        try:
            self.services.ledger.append("push.merged", remote=remote_head, commits=commits, paths=list(paths)[:50])
            self._record_answers(paths)
        except LedgerClosed:
            log.info(
                "%s: the run's ledger is closed; the merged answers are recorded by the next run", self.services.ref.id
            )

    def _record_answers(self, paths: Collection[str] | None = None) -> bool:
        """L4-QMD-012: the rule of the run's start (`Clarifier.reenter`; for a fix unit `record_fix_answers`) applied
        again, so that a run records an answer before it acts on it. `paths` are the paths a merge changed: the unit's
        `questions.md` is read when it is among them (or when no path is known), and the `questions.md` of each fix unit
        that is among them with its own function. Only ledger lines are written (no commit, no index refresh, no mirror
        call). A `questions.md` that cannot be loaded records nothing and is noted as `guard.violation`; the selection
        that follows reads the file as it did and raises the same error. True when an answer or an override was
        recorded."""
        s = self.services
        root = s.worktree.resolve()
        unit_rel = s.ref.path.resolve().relative_to(root).as_posix()
        wrote = False

        def guarded(rel: str, record: Callable[[], bool]) -> bool:
            try:
                return record()
            except SpecError as exc:
                reason = str(exc).replace(str(root) + "/", "").replace(str(s.worktree) + "/", "")[:300]
                key = (rel, "questions file", reason)
                seen = any(  # once per run: the callback and the next selection meet the same file
                    e.type == "guard.violation" and e.run_id == s.app.run_id
                    and (e.data.get("path"), e.data.get("rule"), e.data.get("reason")) == key
                    for e in read_ledger(s.ref.path).events
                )  # fmt: skip
                if not seen:
                    s.ledger.append("guard.violation", path=rel, rule="questions file", action="ignored", reason=reason)
                return False

        def own() -> bool:
            reentry = self._clarifier.reenter((), refresh_index=False)
            return bool(reentry.answered or reentry.overrides)

        own_rel = f"{unit_rel}/{QUESTIONS_FILENAME}"
        if not paths or own_rel in paths:
            wrote = guarded(own_rel, own)
        if paths and any(p != own_rel and p.rpartition("/")[2] == QUESTIONS_FILENAME for p in paths):
            for fix in family_of(self._ctx).units()[1:]:
                fix_rel = f"{fix.path.resolve().relative_to(root).as_posix()}/{QUESTIONS_FILENAME}"
                if fix_rel in paths:
                    wrote = guarded(fix_rel, lambda fix=fix: record_fix_answers(s, fix)) or wrote
        return wrote

    def _scan_outgoing(self) -> None:
        """HB-4 (L4-SEC-007): before every push, the commits the forge does not have yet are read for secrets with the
        redactor's values and token shapes. A hit is `guard.secret {path, kind}` (never the value) and no push; the
        run's final ledger push would carry the same commits, so it is switched off like after a refused push."""
        s = self.services
        base = f"refs/remotes/origin/{self.cfg.forge.base_branch}"
        hits = outgoing_secrets(s.git, s.app.redactor, exclude=(f"refs/remotes/origin/{s.names.branch}", base))
        if not hits:
            return
        self._push_failed = True
        self._push_failure = "secret in the outgoing commits"
        for hit in hits:
            s.ledger.append("guard.secret", path=hit.path, kind=hit.kind)
        raise SecretInPush(hits)

    def _block_secret(self, exc: SecretInPush) -> ExitCode:
        """The unit halts (exit 13) with the reason in the outcome (L4-OPS-009, SCN-OPS-15). The commits that hold the
        secret are discarded first: a hard reset of the worktree to what the forge has, so that the halt (the ledger
        alone) can be pushed and the unit can be retried. Every phase that has the breaker edge takes the halted edge
        (`implementing`, `fixing`, `verifying`, `verified`); in any other phase (the hand-off) the phase stays and
        only the exit code says halted."""
        self.services.ledger.append("breaker.tripped", reason="secret_in_push", paths=[h.path for h in exc.hits][:20])
        self._exit_reason = exc.reason
        self._discard_unpushed()
        phase = Phase(self.state.phase) if self.state.phase else None
        if allowed_edge(phase, Trigger.BREAKER_OR_BUDGET) is not None:
            return self._halt("secret_in_push", exc.reason)
        log.error("%s halted: %s", self.services.ref.id, exc.reason)
        return ExitCode.HALTED

    def _discard_unpushed(self) -> None:
        """Hard reset to `origin/<branch>`, or, when the forge has no such branch yet, to the commit the run started
        the branch from. The run's ledger file lies in the worktree: a checkpoint that committed it is reset with the
        rest, so the writer's copy of its bytes puts it back (`restore_if_tampered`), events and all. The push switch
        that `_scan_outgoing` set goes off: what is left to push holds no secret."""
        s = self.services
        target = s.git.rev_parse(f"refs/remotes/origin/{s.names.branch}") or self._branch_start
        s.git.run("reset", "--hard", "--quiet", target)
        if s.ledger.path is not None:
            s.ledger.path.parent.mkdir(
                parents=True, exist_ok=True
            )  # the reset removed a folder only the run's file was in
        s.ledger.restore_if_tampered()
        self._push_failed = False
        log.warning("%s: the unpushed commits hold a secret and were discarded; only the ledger is pushed", s.ref.id)

    # --- one unit ---------------------------------------------------------------------------------------------

    def run_unit(self) -> UnitRunResult:
        before = self._refold().phase or "none"
        try:
            self._reconcile()
            self._take_spec_edit()
            if (rejected := self._lint_scenarios()) is not None:
                return UnitRunResult(self._outcome(before), rejected)
            self._reentry = self._clarifier.reenter(
                self.services.provider.tasks(self.services.ref), refresh_index=self._may_commit_questions()
            )
            for qid in self._reentry.drafts:
                log.warning("%s has an answer but its Status is still open: set it to `answered` to submit", qid)
            if self._reentry.index_refreshed:  # a human changed a Status in its section, not in the index table
                self._commit_questions("questions index")
            if self._reentry.answered:
                self.answers_recorded()
            if (refused := self._write_accepted()) is not None:
                return UnitRunResult(self._outcome(before), refused)
            code = self._drive()
            code = self._delegate(code)
        except (RoleUnavailable, RoleLimit) as exc:
            code = self._park(exc)
        except deadline.DeadlineReached as exc:  # a step not started or stopped at the soft deadline (D5)
            code = self._defer(exc)  # before `_outcome`: it reads the exit reason `_defer` sets
            return UnitRunResult(self._outcome(before), code, deferred=code == ExitCode.CONTINUE)
        except SecretInPush as exc:
            code = self._block_secret(exc)
        return UnitRunResult(self._outcome(before), code, delegate_answered=self.delegate_answered)

    def idle_run(self) -> bool:
        """This run did nothing for the unit (`is_idle_run` on the ledger as it stands)."""
        return is_idle_run(self._ledger().events, self.services.app.run_id)

    def _delegate(self, code: ExitCode) -> ExitCode:
        """The delegate pass (L4-DLG-003): a run that leaves the unit waiting for an answer (`awaiting_human`, or
        `fixing` with a waiting fix unit) asks the delegate before it closes, after the clarifier and under the unit's
        lease. The hook checks the base branch and the scope itself; this run's config is only the cheap first look, so
        a run with the delegate off reads and writes nothing more. The exit code stays what it was: the answer is read
        by the next run (D4). A role that is missing is the hook's own deferral or escalation, never a parked unit
        (L4-DLG-013)."""
        hook = self.services.hooks.delegate
        if hook is None or code != ExitCode.AWAITING_HUMAN or not self.cfg.delegate.enabled:
            return code
        if self._refold().phase not in (Phase.AWAITING_HUMAN.value, Phase.FIXING.value):
            return code
        try:
            outcome = hook(self._ctx)
        except (RoleUnavailable, RoleLimit) as exc:  # the pass handles its own; one that leaks must not park the unit
            log.warning("%s: the delegate pass ended early: %s", self.services.ref.id, exc)
            return code
        except GitError as exc:  # the answer is optional help: a git failure of the pass keeps the unit's exit code
            log.warning(
                "%s: the delegate pass failed: %s",
                self.services.ref.id,
                self.services.app.redactor.redact_text(str(exc))[:300],
            )
            return code
        self.delegate_answered = outcome.start_run
        if outcome.answered or outcome.escalated or outcome.deferred:
            log.info(
                "%s: delegate: %d answered, %d escalated, %d deferred",
                self.services.ref.id, len(outcome.answered), len(outcome.escalated), len(outcome.deferred),
            )  # fmt: skip
        return code

    def _defer(self, exc: deadline.DeadlineReached) -> ExitCode:
        """The hand-back (L4-IMP-069, D5): `deadline.reached` is recorded from the step that was current, the phase and
        the attempts stay as they are, and the run ends the unit with exit 10. `close` pushes the ledger and the
        branch. Not `_park`: that path is `waiting_capacity`, with a `retry_after`."""
        dl = deadline.current()
        mark = exc.mark if exc.when == "before" else (dl.step if dl is not None else None)
        now = dl.clock.now() if dl is not None else self.services.factory.now()
        data: dict[str, object] = {"when": exc.when}
        if mark is not None:
            data |= {
                "phase": mark.phase, "task": mark.task, "attempt": mark.attempt, "round": mark.round,
                "left_at_start_s": round(mark.left_at_start_s), "estimate_s": round(mark.estimate_s),
                "first": mark.first,
            }  # fmt: skip
        else:  # no step is current (a clarifier call, work before the unit's first check): the unit's phase
            data |= {"phase": self.state.phase or "none", "first": False}
        if dl is not None:
            data["left_s"] = round(dl.remaining_s())
        if exc.when == "during":
            data |= {"during": exc.during, "gate": exc.gate}
            if mark is not None:
                data["ran_s"] = round(max(0.0, (now - mark.started_at).total_seconds()))
        data["reason"] = exc.reason
        data["fix_unit"] = exc.fix_unit  # a fix unit's stop belongs to that unit's window (D7)
        self.services.ledger.append("deadline.reached", **{k: v for k, v in data.items() if v is not None})
        if dl is not None:
            dl.step = None
        if exc.when == "during" and mark is not None and (halted := self._repeated_stop(exc, mark)) is not None:
            return halted
        self._exit_reason = self.services.app.redactor.redact_text(self._deferred_reason(exc, mark))[:300]
        log.warning("%s: %s", self.services.ref.id, self._exit_reason)
        return ExitCode.CONTINUE

    def _repeated_stop(self, exc: deadline.DeadlineReached, mark: deadline.StepMark) -> ExitCode | None:
        """D7: a counted stop (`deadline.is_counted`) of a task and phase, or of a round, that makes `MAX_STOPS` in its
        window halts the unit with `deadline_repeated`; the reason shows both stops' time left against their estimate.
        None when the stop is not the second."""
        task = None if mark.round is not None else mark.task
        found = deadline.stops(self._events(), task, mark.phase, fix_unit=exc.fix_unit)
        counted = deadline.is_counted(
            {"first": mark.first, "left_at_start_s": mark.left_at_start_s, "estimate_s": mark.estimate_s}
        )
        phase = Phase(self.state.phase) if self.state.phase else None
        if not counted or len(found) < deadline.MAX_STOPS or allowed_edge(phase, Trigger.BREAKER_OR_BUDGET) is None:
            return None
        first, last = found[-deadline.MAX_STOPS :]
        (l1, e1), (l2, e2) = (
            (e.data.get("left_at_start_s"), e.data.get("estimate_s")) for e in (first, last)
        )  # fmt: skip
        where = f"round {mark.round}" if task is None else f"task {task} {mark.phase}"
        found_budget = job_budget(self.cfg, self.services.app.environ)  # L4-IMP-078: the fix of the real source
        source = found_budget.source if found_budget else None
        detail = (  # the fix first, the stops last: `_halt` keeps 600 characters of it
            f"{where} does not fit in one job: {raise_fix(source)} or split the task, "
            f"then l4 retry --unit {self.services.ref.id} --reason TEXT (stopped twice: {l1} s left for an estimate "
            f"of {e1} s, then {l2} s for {e2} s)"
        )
        event: dict[str, object] = {
            "reason": "deadline_repeated", "phase": mark.phase, "stops": deadline.MAX_STOPS, "detail": detail,
        }  # fmt: skip
        if task is not None:
            event["task"] = task
        if exc.fix_unit:
            event["fix_unit"] = exc.fix_unit
        self.services.ledger.append("breaker.tripped", **event)
        return self._halt("deadline_repeated", detail, cap=600)

    def _deferred_reason(self, exc: deadline.DeadlineReached, mark: deadline.StepMark | None) -> str:
        """The unit's exit reason: the four texts of D5. With no mark, the unit's phase stands for the step."""
        if mark is None:
            where = self.state.phase or "none"
        elif mark.round is not None:
            where = f"round {mark.round} {mark.phase}"
        else:
            where = f"task {mark.task} {mark.phase}"
        if exc.when == "before":
            if mark is not None:
                detail = exc.reason or f"{mark.left_at_start_s:.0f} s left, step estimated {mark.estimate_s:.0f} s"
            else:  # the probe guard hands back before any step has a mark
                detail = exc.reason or "the soft deadline had passed"
            return f"soft deadline: {where} not started ({detail}); the next run continues it"
        during = f"{exc.during} {exc.gate}" if exc.gate else str(exc.during)
        return f"soft deadline: {where} stopped ({during}); the next run runs it again"

    def _write_accepted(self) -> ExitCode | None:
        """The accepted review findings of this unit go into its folder before any agent step, in a checkpoint commit
        of their own, and only when the bytes differ from the head: the agent step puts the protected `.l4/` paths back
        to the step's base, which would remove a file that is not committed yet. After the hand-off commit the branch
        stays at H: nothing is written. A carrier path that is a link, or a folder in the file's place, rejects the
        unit with that reason (the code is returned); nothing is written."""
        if self._accepted is None or (self.state.phase and Phase(self.state.phase) in _AFTER_HAND_OFF):
            return None
        s = self.services
        plan_id, items = self._accepted
        try:
            if not write_accepted_carrier(s.ref.path, plan_id, items):
                return None
        except UnsafeFile as exc:
            return self._reject([f"the accepted review findings cannot be written: {exc}"])
        rel = (s.ref.path / ACCEPTED_FILE).resolve().relative_to(s.worktree.resolve()).as_posix()
        s.git.run("add", "--", rel)
        if s.git.run("diff", "--cached", "--quiet", check=False).returncode == 0:
            return None
        trailers = CommitTrailers(
            unit=s.ref.id, run_id=s.app.run_id, iteration=max(self.state.iteration, 1),
            phase=self.state.phase or "intake",
        )  # fmt: skip
        s.git.commit(f"docs({s.ref.name}): accepted review findings [skip ci]", trailers)
        self._start = s.git.rev_parse("HEAD")  # this commit alone must not make the branch worth pushing
        log.info("%s: %d accepted review item(s) committed in %s", s.ref.id, len(items), ACCEPTED_FILE)
        return None

    def answers_recorded(self) -> None:
        """`question.answered` was just appended (for the unit or for its open fix unit): when that changed which
        questions are open, the mirror is synced once, before any agent step, so `l4:needs-answers` goes when the last
        answer is recorded and not at the next push (live MF-1: it stayed for ten minutes after the answer). Labels
        only: the sticky note is left as it is."""
        before = tuple(self.state.questions.open)
        if tuple(self._refold().questions.open) != before:
            self._sync_mirror()

    def resume(
        self,
        reason: str,
        *,
        signal: str | None = None,
        by: str | None = None,
        actor: tuple[str, str | None] | None = None,
        extend_fix_rounds: int | None = None,
        extend_feedback_rounds: int | None = None,
        event: str = "unit.resumed",
        trigger: Trigger | None = Trigger.RESUMED,
        what: str = "resume",
        note_task: str | None = None,
        note_fix_unit: str | None = None,
        close_fix_unit: str | None = None,
    ) -> UnitRunResult:
        """`l4 resume` (L4-IMP-013, SCN-RES-01, SCN-RES-03): `unit.resumed{reason}` and the halted or escalated unit
        goes back to the phase it was halted from (`verifying` for an escalated one). Nothing else runs; the next
        `l4 run` continues the unit. `signal` (`label:<event id>`) and `by` (`member`) say that a member's `l4:resume`
        label asked for it: one resume per signal. `actor` (`l4.actor`: kind and marker) is what the command `l4 retry`,
        `l4 resume` or `l4 restart` records beside the reason (L4-OPS-025); a label records none. `extend_fix_rounds`
        records `budget.extended` first, so that the fold has the extra rounds when the verifier decides again;
        `extend_feedback_rounds` is the same for the feedback limit (`feedback_rounds` in the same event,
        L4-FBK-006).

        `l4 retry` is the same step with its own words (L4-OPS-001): `event` is `unit.retried` (it folds like
        `unit.resumed`), `what` is `retry` (the subject of the commit), and `trigger` is the edge of the phase it
        leaves (`capacity_restored`, `retry_requested`). `close_fix_unit` (a retry of a unit in `fixing` whose open fix
        unit waits on a person, L4-VER-095) is recorded in the event and `trigger` is None: no edge is taken, the unit
        stays `fixing`, and the run that follows closes the fix unit before it selects a task (`fix_hook`).

        The commit of this step would bury a person's change to the unit folder (review M3), so the tail is checked
        first: a halted or escalated unit takes `spec_edit_since_stop` instead (L4-OPS-003), an `in_review` unit takes
        `spec_edit_after_handoff`, and a unit that waits for capacity records `spec.edit_seen` and takes the edit as
        soon as `capacity_restored` has put it in a phase that can (`fixing` cannot: its fix unit ends first)."""
        before = self._refold().phase or "none"
        self._commit_what = what
        extra = {k: v for k, v in (("by", by), ("signal", signal)) if v}
        binding = {k: v for k, v in (("note_task", note_task), ("note_fix_unit", note_fix_unit)) if v}  # L4-OPS-018
        if extend_fix_rounds or extend_feedback_rounds:
            rounds = {
                k: v for k, v in (("fix_rounds", extend_fix_rounds), ("feedback_rounds", extend_feedback_rounds)) if v
            }
            self.services.ledger.append("budget.extended", **rounds, reason=reason[:300], **extra)
        who = {"actor": actor[0], "marker": actor[1]} if actor is not None else {}  # a command's, never a label's
        closing = {"close_fix_unit": close_fix_unit} if close_fix_unit else {}
        self.services.ledger.append(event, reason=reason[:300], **extra, **who, **binding, **closing)
        if trigger is not None:
            self._notes = ()  # the halted section is out of date: the mirror says nothing is waiting
        edit = self._spec_edit() if self._takes_spec_edit else None
        stop_edge = {
            Phase.HALTED.value: Trigger.SPEC_EDIT_SINCE_STOP, Phase.ESCALATED.value: Trigger.SPEC_EDIT_SINCE_STOP,
            Phase.IN_REVIEW.value: Trigger.SPEC_EDIT_AFTER_HANDOFF,
        }.get(before)  # fmt: skip
        context: dict[str, object] = {}
        if edit is not None and stop_edge is not None:
            trigger, context = stop_edge, {"commits": list(edit.shas)[-MAX_EDIT_COMMITS:]}
        elif edit is not None:
            self._see_spec_edit(edit)  # this step's commit buries it: the run that follows takes it
        if trigger is not None:
            self._go(trigger, **context)
        else:
            self._refold()  # no edge: the fix unit still waits, and the run that follows closes it
        if edit is not None and context:  # the tasks that cite a changed criterion are open again (L4-OPS-015)
            self._reopen(edit.base)
        else:
            self._take_pending_spec_edit()  # `capacity_restored` put the unit in a phase that can take it
        return UnitRunResult(self._outcome(before), ExitCode.OK)

    def _spec_edit(self) -> SpecEdit | None:
        """L4-OPS-003, L4-OPS-014, SCN-OPS-06, SCN-OPS-07: a person's commits after the harness's last commit changed a
        file of the unit folder that is not the harness's and has no channel of its own. A change elsewhere, `src/` for
        one, is not a change of the spec."""
        s = self.services
        return spec_edit_since_harness(s.git, "HEAD", s.ref.path.resolve().relative_to(s.worktree.resolve()).as_posix())

    def _reopen(self, base: str) -> list[str]:
        """A spec edit was taken: on a Kiro unit the tasks that cite a changed criterion are `[ ]` again (OPS-015)."""
        return reopen_for_changed_requirements(
            self.services, base, phase=self.state.phase or "implementing", iteration=self.state.iteration
        )

    def _take_spec_edit(self) -> None:
        """L4-OPS-014, design D13, at the start of a run, when the worktree is at the remote head: a person's push to
        the unit folder takes `spec_edited` to `implementing` from every phase that is not finished. The run records
        `unit.retried{reason: "spec edited", signal: "spec_edit:<head>", by: "push"}` (it folds like a resume), and a
        unit escalated at the fix-round or feedback limit gets one round of that kind first, once for each head (a
        signal already recorded grants nothing). `implementing` needs no edge but reaches the reopening of D14 as well;
        `fixing` and `waiting_capacity` have no edge: the run records `spec.edit_seen` and takes the edit when the fix
        unit ends or capacity is restored (`_take_pending_spec_edit`), because the unit's own commits will bury the
        person's commit."""
        if not self._takes_spec_edit:  # `l4 verify`: the edit is left for the next `l4 run`, but not buried (review L3)
            return self._see_spec_edit()
        self._take_pending_spec_edit()
        phase = Phase(self.state.phase) if self.state.phase else None
        if phase in (Phase.FIXING, Phase.WAITING_CAPACITY):  # no edge takes it here: recorded, taken later (review M3)
            return self._see_spec_edit()
        if phase is not Phase.IMPLEMENTING and phase not in SPEC_EDIT_PHASES:
            return
        edit = self._spec_edit()
        if edit is None:
            return
        if phase is not Phase.IMPLEMENTING:
            self._record_spec_edit(phase, edit)
        self._reopen(edit.base)

    def _see_spec_edit(self, edit: SpecEdit | None = None) -> None:
        """A person's spec edit on a unit that cannot take it now (`fixing`, `waiting_capacity`, a verify):
        `spec.edit_seen{head, base, commits}`, once for each head. A pending edit of an earlier head keeps its older
        `base` (the reopening diffs from where the spec was last the harness's) and its commits."""
        edit, pending = edit or self._spec_edit(), self.state.pending_spec_edit
        if edit is None or edit.signal in self.state.resumed_signals or (pending and pending.head == edit.head):
            return
        base = pending.base if pending else edit.base
        commits = [
            *(pending.commits if pending else []),
            *(c for c in edit.shas if not pending or c not in pending.commits),
        ]
        self.services.ledger.append("spec.edit_seen", head=edit.head, base=base, commits=commits[-MAX_EDIT_COMMITS:])
        self._refold()

    def _take_pending_spec_edit(self) -> bool:
        """The `spec.edit_seen` of a run that found the unit `fixing` or `waiting_capacity` is taken as soon as the unit
        is in a phase of `SPEC_EDIT_PHASES` or in `implementing`: right after the fix unit ends (`verifying`, before
        the verifier runs), right after `capacity_restored`, or at the start of a later run. The edge is the push's
        own (`_record_spec_edit`), and the Kiro tasks that cite a changed criterion reopen against the recorded
        base."""
        pending = self.state.pending_spec_edit
        phase = Phase(self.state.phase) if self.state.phase else None
        if pending is None or not self._takes_spec_edit:
            return False
        edit = SpecEdit(tuple(pending.commits), pending.base, pending.head)
        if phase is Phase.IMPLEMENTING:  # no edge to take, but the edit is consumed and the tasks reopen (D14)
            self.services.ledger.append("unit.retried", reason="spec edited", signal=edit.signal, by="push")
            self._refold()
        elif phase in SPEC_EDIT_PHASES:
            self._record_spec_edit(phase, edit)
        else:
            return False
        self._reopen(edit.base)
        return True

    def _record_spec_edit(self, phase: Phase | None, edit: SpecEdit) -> None:
        ledger, extra = self.services.ledger, {"signal": edit.signal, "by": "push"}
        if phase is Phase.ESCALATED and edit.signal not in self.state.resumed_signals:
            rounds = (
                {"feedback_rounds": 1}
                if feedback_rounds_exhausted(self.state)
                else {"fix_rounds": 1}
                if fix_rounds_exhausted(self.cfg, self.state)
                else {}
            )
            if rounds:
                ledger.append("budget.extended", **rounds, reason="spec edited", **extra)
        ledger.append("unit.retried", reason="spec edited", **extra)
        self._notes = ()  # the note of the stop is out of date: the mirror says nothing is waiting
        self._go(Trigger.SPEC_EDITED, commits=list(edit.shas)[-MAX_EDIT_COMMITS:])

    def _reconcile(self) -> None:
        """A step that a killed run left half done is reconciled before anything else (L4-STA-003). A restored
        snapshot's copy of the killed run's ledger is dropped (its committed part is the record), then the state is
        folded again."""
        if reconcile(self.services.git, self.services.ref, self.services.ledger) is not None:
            self._refold()

    def _may_commit_questions(self) -> bool:
        """Before verification only: a `[skip ci]` commit on the head of a unit in review hides its pipeline."""
        return (Phase(self.state.phase) if self.state.phase else None) in _LINT_PHASES

    def _validate_kiro(self) -> ExitCode | None:
        """L4-KSP-003, before any agent or probe: under `sdd.enforce` a Kiro leaf without `_Requirements:_` (unless it
        is TDD-exempt), a reference that no requirement has, a missing file, a task line outside Kiro's grammar and a
        JSON Task Dependency Graph that is wrong are errors that reject the unit, exactly like `_discover`. A done
        leaf's missing or unresolvable link and a graph block that is not JSON are warnings (L4-KSP-006)."""
        s = self.services
        report = s.provider.validate(s.ref, strict=True)
        reasons = (
            []
            if report.valid
            else [f"{i.path}{f':{i.line}' if i.line else ''}: {i.message}" for i in report.issues if i.level == "ERROR"]
        )
        reasons += self._forbidden_reasons()
        self._warn_test_paths()
        return self._reject(reasons) if reasons else None

    def _validate_openspec(self) -> ExitCode | None:
        """L4-ADO-007, before any agent or probe and before the scenario lint: the provider's strict validation and
        the Purpose of a capability new to `openspec/specs/` (L4-OSP-007), as a Kiro unit is validated. Every error
        is a reason (each cut at 600 characters, an archive refusal with its hint: L4-ADO-008) and rejects the unit."""
        s = self.services
        if (Phase(self.state.phase) if self.state.phase else None) not in _OPENSPEC_INTAKE_PHASES:
            return None
        target = self.cfg.forge.base_branch
        try:
            report = s.provider.validate(s.ref, strict=True)
        except OpenSpecUnavailable:
            raise  # as before: the message says to run `l4 doctor`
        except Exception as exc:  # noqa: BLE001 - a validation that cannot run is a rejection with a reason, not a crash
            return self._reject([f"validation could not run: {type(exc).__name__}: {exc}"[:600]])
        reasons = intake_errors(report, target)
        reasons += intake_errors(
            ValidationReport(False, tuple(purpose_issues(s.ref.path, s.worktree / "openspec" / "specs"))), target
        )
        reasons += self._forbidden_reasons()
        self._warn_test_paths()
        return self._reject(reasons) if reasons else None

    def _forbidden_reasons(self) -> list[str]:
        """L4-YOLO-092, before any agent or probe: a pending task that names a file `odd.forbidden_paths` forbids, which
        the unit's worktree does not have, rejects the unit (the write guard would remove it after every step). Only in
        the phases before implementing: a unit already implementing, waiting or clarifying is not rejected."""
        s = self.services
        if (Phase(self.state.phase) if self.state.phase else None) not in _OPENSPEC_INTAKE_PHASES:
            return []
        tree = tracked_tree(s.git, "HEAD")  # what the branch tracks, not what lies on disk
        named = forbidden_named(s.ref, tree.has, self.cfg.odd.forbidden_paths, nested=tree.nested)
        return [found.message for found in named if found.blocker]

    def _warn_test_paths(self) -> None:
        """L4-YOLO-094, at the unit start: a pending task that delivers documentation which a test glob covers is logged
        as a warning (the freeze would restore its files after red). It never rejects the unit and changes no exit
        code; like the intake, it only reads a unit that has not started implementing."""
        s = self.services
        if (Phase(self.state.phase) if self.state.phase else None) not in _OPENSPEC_INTAKE_PHASES:
            return
        tdd = self.cfg.tdd
        try:
            found = test_path_named(
                s.ref, tdd.test_globs, tdd.test_support_globs, self.cfg.verifier.evidence.scope_exempt
            )
        except Exception:  # noqa: BLE001 - a spec file that cannot be read is the provider's finding, not a crash here
            return
        for finding in found:
            log.warning("%s: %s: %s", finding.code, s.ref.id, finding.body)

    def _reject(self, reasons: list[str]) -> ExitCode:
        s = self.services
        s.ledger.append("unit.rejected", reasons=reasons)
        log.error("%s rejected: %s", s.ref.id, "; ".join(reasons))
        self._exit_reason = f"rejected: {'; '.join(reasons)}"[:300]  # a delivery plan records it (L4-YOLO-013)
        return ExitCode.REJECTED

    def _lint_scenarios(self) -> ExitCode | None:
        """L4-ODD-004, before any agent or probe: a pair of scenarios with the same WHEN and a different THEN becomes
        a question that blocks the pending tasks. It is committed at once, but only reaches the remote when the run
        does more than park or reject the unit (`_worth_pushing`); otherwise the next run raises it again. A Kiro
        unit has no scenarios: it is validated instead (`_validate_kiro`), and the exit code is that rejection's."""
        s = self.services
        if not self._may_commit_questions():
            return None
        if s.ref.framework is not Framework.OPENSPEC:
            return self._validate_kiro()
        if (rejected := self._validate_openspec()) is not None:
            return rejected
        base = base_criteria(s.worktree / "openspec" / "specs") if s.ref.framework is Framework.OPENSPEC else []
        removed = replaced_requirements(s.ref.path) if s.ref.framework is Framework.OPENSPEC else frozenset()
        conflicts = scenario_conflicts(s.provider.criteria(s.ref), base, removed)
        tasks = s.provider.tasks(s.ref)
        ids = raise_scenario_questions(s.ref.path, s.ref.name, conflicts, tasks, redactor=s.app.redactor)
        titles = question_titles(s.ref.path) if ids else {}
        for qid in ids:
            s.ledger.append(
                "question.raised", id=qid, kind="ambiguous", source="intake_lint", title=titles.get(qid, "")
            )
        if ids:
            log.warning("%s: conflicting scenarios, questions raised: %s", s.ref.id, ", ".join(ids))
        opened = []
        if s.ref.framework is Framework.OPENSPEC:
            opened = raise_open_questions(s.ref.path, s.ref.name, tasks, redactor=s.app.redactor)
            file = QuestionsFile.load(s.ref.path / QUESTIONS_FILENAME)
            kinds = {q.id: q.kind.value for q in file.questions if q.kind} if file else {}
            titles = {q.id: q.title for q in file.questions} if file else {}
            for qid in opened:
                s.ledger.append(
                    "question.raised",
                    id=qid,
                    kind=kinds.get(qid, "ambiguous"),
                    source="intake_open_questions",
                    title=titles.get(qid, ""),
                )
            if opened:
                log.warning("%s: open questions in design.md, questions raised: %s", s.ref.id, ", ".join(opened))
        if ids or opened:
            self._commit_questions("questions")
            # this commit alone must not make the branch worth pushing (`_worth_pushing`): a run that then parks or
            # rejects the unit raises the same questions again next time instead of freezing today's spec copy
            self._start = s.git.rev_parse("HEAD")
        return None

    def _commit_questions(self, what: str) -> None:
        commit_questions(self.services, phase=self.state.phase, iteration=self.state.iteration, what=what)

    def _record_limit(self, exc: Exception) -> None:
        if isinstance(exc, RoleLimit) and exc.result.limit is not None:
            limit = exc.result.limit
            self.services.ledger.append(
                "availability.limit", tool=limit.tool, kind=limit.kind, source=limit.source, excerpt=limit.raw_excerpt
            )  # fmt: skip

    def _park(self, exc: Exception) -> ExitCode:
        self._record_limit(exc)
        context: dict[str, object] = {"reason": str(exc)[:200]}
        retry_after = _retry_after(exc)
        if retry_after is None:  # nothing says when, whatever the cause: look again after the default (L4-OPS-009)
            wait = timedelta(seconds=duration_seconds(self.cfg.availability.default_cooldown))
            retry_after = iso_utc(self.services.factory.now() + wait)
        if retry_after:
            context["retry_after"] = retry_after
            log.warning("%s: waiting_capacity, retry_after %s: %s", self.services.ref.id, retry_after, exc)
        else:
            log.warning("%s", exc)
        redact = self.services.app.redactor.redact_text
        self._exit_reason = redact(f"waiting_capacity: {exc}")[:300]
        app = self.services.app
        platform, environment = platform_of(self.cfg, app.environ, origin_url(app.repo, app.environ))
        section = capacity_section(
            exc, base=self.cfg.forge.base_branch, now=self.services.factory.now(), retry_after=retry_after,
            platform=platform, environment=environment, profiles=self.cfg.profiles,
        )  # fmt: skip
        self._notes = _sections(redact(section))  # before the phase change, which syncs the mirror
        edge = self._go(Trigger.REQUIRED_ROLE_UNAVAILABLE, **context)
        return ExitCode(edge.exit_code if edge.exit_code is not None else ExitCode.WAITING_CAPACITY)

    def _drive(self) -> ExitCode:
        while True:
            phase = Phase(self.state.phase) if self.state.phase else None
            if phase is None:
                rejected = self._discover()
                if rejected is not None:
                    return rejected
            elif phase is Phase.INTAKE:
                self._go(Trigger.INTAKE_ALL_PASS)
            elif phase is Phase.READY:
                self._select()
                self._go(Trigger.LEASE_ACQUIRED)
            elif phase is Phase.IMPLEMENTING:
                code = self._implement()
                if code is not None:
                    return code
            elif phase in (Phase.IMPLEMENTED, Phase.VERIFYING):
                code = self._verify(phase)
                if code is not None:
                    return code
            elif phase is Phase.VERIFIED:
                if self.state.open_fix_unit and self.services.hooks.fix is not None:
                    self._go(Trigger.MINOR_FINDINGS_FIX, fix=self.state.open_fix_unit)
                    continue
                return self._hand_off()
            elif phase is Phase.FIXING:
                code = self._fix()
                if code is not None:
                    return code
                self._take_pending_spec_edit()  # the fix unit ended: a spec edit seen while fixing is taken (OPS-014)
            elif phase is Phase.CLARIFYING:
                code = self._clarify()
                if code is not None:
                    return code
            elif phase is Phase.AWAITING_HUMAN:
                if ready := self._verdicts_ready():
                    self._notes = ()  # the question list is out of date once the verdicts are in
                    self._go(Trigger.VERDICTS_ANSWERED, questions=ready)
                    continue
                if self._reentry is None or not self._reentry.unblocks:
                    if (legacy := self._legacy_round()) is not None:
                        return self._raise_legacy_verdicts(legacy)
                    log.info("%s: awaiting a human: no submitted answer frees a task", self.services.ref.id)
                    section = awaiting_section(self._ctx, drafts=self._drafts())
                    self._notes = _sections(
                        section or verdict_section(self._ctx, self.state.verdicts_consumed, self.state.verdicts_raised)
                    )
                    return ExitCode.AWAITING_HUMAN
                self._notes = ()  # the question list is out of date once answers are in
                self._go(Trigger.ANSWERS_SUBMITTED, questions=list(self._reentry.unblocks))
            elif phase is Phase.WAITING_CAPACITY:
                self._notes = ()  # the capacity note is out of date: a re-park writes it again
                self._go(Trigger.CAPACITY_RESTORED)
                self._take_pending_spec_edit()  # a spec push seen while the agents were missing (review M3)
            elif phase is Phase.REJECTED:
                return ExitCode.REJECTED
            elif phase is Phase.IN_REVIEW:
                if not self._review():
                    log.info("%s is in_review: nothing to do", self.services.ref.id)
                    return ExitCode.OK
            elif phase in _NOTHING_TO_DO:
                log.info("%s is %s: nothing to do", self.services.ref.id, phase.value)
                return ExitCode.OK
            else:
                log.error("%s is %s", self.services.ref.id, _NEEDS_A_HUMAN[phase])
                self._exit_reason = f"{phase.value}: {_NEEDS_A_HUMAN[phase]}"[:300]
                return ExitCode.HALTED

    def _review(self) -> bool:
        """A unit in `in_review` (SPEC 12.0, M1.9): the worktree's HEAD is the remote branch head, so a commit after H
        that the harness did not make (G1), or the project's own CI recorded red on H (G2), takes the unit back to
        `verifying` (answers and spec edits to `implementing`) before anything else happens. False: it waits for the
        merge."""
        s = self.services
        unit_rel = s.ref.path.resolve().relative_to(s.worktree.resolve()).as_posix()
        after = after_handoff(s.git, "HEAD", s.ref.name, unit_rel, recorded=self.state.ready_head)
        found = review_trigger(after, self.state)
        if found is None:
            return False
        self._notes = (review_note(found),)  # the mirror shows why the MR is a draft again, from the first sync on
        self._go(found.trigger, **found.context)
        if found.trigger is Trigger.SPEC_EDIT_AFTER_HANDOFF and (base := self._before_first_foreign(after)) is not None:
            self._reopen(base)  # the tasks that cite a changed criterion are open again (L4-OPS-015)
        return True

    def _before_first_foreign(self, after: AfterHandoff) -> str | None:
        """The last commit before the person's first one after the hand-off: the spec as the harness left it."""
        return self.services.git.rev_parse(f"{after.foreign[0].sha}^") if after.foreign else None

    def _discover(self) -> ExitCode | None:
        """A unit without a phase: intake, or straight to `implemented` when every task is already done."""
        reasons = []
        tasks = self.services.provider.tasks(self.services.ref)
        if not tasks:
            reasons.append("the unit has no tasks")
        if not self.cfg.gates.test.command.strip():
            reasons.append("gates.test.command is not configured: there is no test oracle")
        if reasons:
            self.services.ledger.append("unit.rejected", reasons=reasons)
            log.error("%s rejected: %s", self.services.ref.id, "; ".join(reasons))
            self._exit_reason = f"rejected: {'; '.join(reasons)}"[:300]  # a delivery plan records it (L4-YOLO-013)
            return ExitCode.REJECTED
        pending = any(not t.done for t in required(tasks))
        self._go(Trigger.UNIT_DISCOVERED_PENDING if pending else Trigger.UNIT_DISCOVERED_DONE)
        return None

    def _select(self) -> Selected:
        """Probe the implementer once per run; `RoleUnavailable` (exit 12) parks the unit."""
        if self._selected is None:
            self._selected = self.services.factory.for_role("implementer", self.services.ref.id)
        return self._selected

    def _workbench(self, selected: Selected | None = None) -> Workbench:
        s = self.services
        wb = make_workbench(
            cfg=self.cfg, app=s.app, ref=s.ref, provider=s.provider, worktree=s.worktree, git=s.git, ledger=s.ledger,
            sandbox=s.sandbox, selected=selected or self._select(), iteration=self.state.iteration, push=self.push,
        )  # fmt: skip
        wb.previous_attempt = self._previous_attempt
        wb.stall_plan = stall_plan_for(wb, s.factory, task_veto=self._veto_of)  # L4-IMP-115, read when a step stalls
        if self._activated is not None:
            wb.activated_plan, wb.activated_digest = self._activated
        return wb

    def _clarifier_available(self) -> bool:
        """The hook exists, the clarifier is on and `roles.clarifier` names a profile: with none configured the
        clarifier is absent and questions go straight to a human (no `clarifier unavailable` note on the MR)."""
        return self.services.hooks.clarify is not None and self.cfg.clarifier.enabled and bool(self.cfg.roles.clarifier)

    def _to_clarifier(self, ids: list[str]) -> None:
        self._sent.update(ids)
        self._go(Trigger.QUESTIONS_TO_CLARIFIER, questions=ids)

    def _await_human(self, ids: list[str], **context: object) -> ExitCode:
        self._notes = _sections(awaiting_section(self._ctx, drafts=self._drafts()))
        edge = self._go(Trigger.QUESTIONS_BLOCKING, questions=ids, **context)
        return ExitCode(edge.exit_code if edge.exit_code is not None else ExitCode.AWAITING_HUMAN)

    def _drafts(self) -> tuple[str, ...]:
        return self._reentry.drafts if self._reentry else ()

    def _clarify(self) -> ExitCode | None:
        """A unit in `clarifying`: run the hook, or send the unit to a human when there is none. The hook's outcome
        names the phase that follows; its sticky section goes to the mirror with the edge. None: the unit is back in
        `implementing`."""
        hook = self.services.hooks.clarify if self._clarifier_available() else None
        context: dict[str, object] = {}
        section: str | None = None
        trigger = Trigger.CLARIFIER_NEEDS_HUMAN
        if hook is not None:
            try:
                outcome = hook(self._ctx)
            except (RoleUnavailable, RoleLimit) as exc:  # L4-CLR-005: no clarifier is not exit 12, a human decides
                self._record_limit(exc)
                log.warning("%s: clarifier unavailable, a human must answer: %s", self.services.ref.id, exc)
                context = {"reason": f"clarifier unavailable: {str(exc)[:160]}"}
                section = awaiting_section(self._ctx, clarifier_unavailable=True, drafts=self._drafts())
            else:
                if outcome.next_phase == "implementing":
                    trigger = Trigger.CLARIFIER_ANSWERED_ALL
                else:
                    section = outcome.sticky_section
                    if not outcome.clarifier_available:
                        down = [r for r in outcome.results.values() if r.reply_status == "unavailable" and r.reasons]
                        why = down[0].reasons[0] if down else "no reason given"
                        context = {"reason": f"clarifier unavailable: {why[:160]}"}
        else:
            section = awaiting_section(self._ctx, drafts=self._drafts())
        if trigger is Trigger.CLARIFIER_NEEDS_HUMAN:
            self._notes = _sections(section)
        edge = self._go(trigger, **context)
        return None if edge.exit_code is None else ExitCode(edge.exit_code)

    def _questions(self) -> QuestionsFile | None:
        return QuestionsFile.load(self.services.ref.path / QUESTIONS_FILENAME)

    def _implement(self) -> ExitCode | None:
        """Task after task. None: the unit moved to another phase (`implemented`, `clarifying`) and the run goes on;
        otherwise the run's exit code."""
        wb = self._workbench()
        ledger = self.services.ledger
        carries: dict[str, NearPass] = {}  # task -> the near pass a limit cut short, for its next profile (L4-IMP-100)
        while True:
            self._close_parents(wb)
            if self._record_answers():  # L4-QMD-012: an answer is recorded before the selection acts on it
                self.answers_recorded()
            tasks = self.services.provider.tasks(self.services.ref)
            file = self._questions()
            open_ids = open_blocking_questions(file, tasks)
            if self._clarifier_available():
                done = clarified_ids(self._events())
                if fresh := [q for q in open_ids if q not in done and q not in self._sent]:
                    self._to_clarifier(fresh)
                    return None
            pending = [t.key for t in required(tasks) if not t.done]
            blocked = blocked_tasks(file.questions, pending, file.unreadable_ids) if file else frozenset()
            task = select_next_step(tasks, blocked)
            if task is None:
                stuck = unselectable(tasks)
                if stuck:
                    reason = f"task {stuck[0].key} cannot be selected: its checkbox is not an empty `[ ]`"
                    ledger.append("breaker.tripped", reason="unselectable_task", task=stuck[0].key)
                    return self._halt("unselectable_task", reason)
                if questions_hold(tasks, blocked):
                    return self._await_human(open_ids)
                self._go(Trigger.ALL_LEAVES_DONE)
                return None
            limited = False
            try:
                outcome = run_task(wb, task, escalate=self._escalate, carry=carries.pop(task.key, None))
            except BaselineFailed as exc:
                ledger.append("breaker.tripped", reason="baseline_failed", detail=str(exc))
                return self._halt("baseline_failed", str(exc))
            except PlantedLink as exc:
                return self._halt_planted_link(exc, task.key)
            except RoleLimit as exc:
                limited = True  # the task starts again: a move's veto holds for it (L4-IMP-094 D1)
                if exc.carry is not None:  # the red commit stays, so the changes the limited attempt began with do too
                    carries[task.key] = exc.carry
                wb = self._fall_back(exc, wb, task.key)
                continue
            finally:
                self._task_selected = None  # the task's own profile ends with the task (escalate-and-note D4)
                if not limited:
                    self._task_veto = None
            if outcome.status == "blocked":
                rounds = self._rounds[task.key] = self._rounds.get(task.key, 0) + 1
                if self._clarifier_available() and rounds <= MAX_CLARIFIER_ROUNDS_PER_TASK:
                    self._to_clarifier(outcome.question_ids)
                    return None
                if self._clarifier_available():  # M1: implementer-tdd-loop 1.24 replaces this with the real budgets
                    log.warning("%s: task %s blocked again after %d rounds", self.services.ref.id, task.key, rounds - 1)
                    return self._await_human(
                        outcome.question_ids, task=task.key, reason=f"clarifier rounds exhausted for task {task.key}"
                    )
                return self._await_human(outcome.question_ids, task=task.key)
            if outcome.status == "halt":
                return self._halt("max_task_attempts", outcome.reason)  # `run_task` halts only on the attempt limit

    def _halt_planted_link(self, exc: PlantedLink, task: str) -> ExitCode:
        """A gate run planted a symbolic link on a path the harness restores (L4-SEC-021): the unit halts at once, like
        a secret in a push, with the evidence in the ledger (`breaker.tripped{links}` and the `guard.violation`s) and
        the paths at the front of the detail. The harness already removed the link and wrote nothing through it."""
        links = [{"path": u.link, "points_to": u.target, "where": u.where} for u in exc.links][:20]
        self.services.ledger.append("breaker.tripped", reason="planted_link", task=task, links=links)
        return self._halt("planted_link", f"task {task}: {exc}")

    def _veto_of(self, task: str | None) -> Constraint | None:
        """A move's spent veto of `task` (L4-IMP-094 D1), None when no move of this run set one for it."""
        return self._task_veto[1] if self._task_veto is not None and self._task_veto[0] == task else None

    def switch_profile(self, limit: RunResult | LimitSignal, task: str | None = None) -> Selected:
        """The implementer hit a limit: cool it down and select the next profile. The one place `_selected` changes
        after the first selection, so a caller that saw the limit itself (M1.3's fix loop, the audit writer) goes
        through here and every later task and the outcome follow the new profile."""
        task_profile, self._task_selected = self._task_selected, None
        previous = task_profile or self._select()
        # a move of this task refused its spent profiles (L4-IMP-094 D1): every fallback of the task refuses them too,
        # a later limit included, but the run's profile does not keep that veto for later tasks
        signal = limit if isinstance(limit, LimitSignal) else limit.limit
        # a stall limit's fallback also refuses the profiles that are spent for the task's phase (L4-IMP-115): it asks
        # again from the chain's start, and a spent profile would end the task at once. Neither veto outlives the move
        vetoes = tuple(c for c in (self._veto_of(task), signal.veto if signal is not None else None) if c is not None)
        asked = previous if not vetoes else _with_constraints(previous, vetoes)
        try:
            chosen = self.services.factory.on_limit(asked, limit)
        except WaitingCapacity as exc:
            # a short cool-down is waited out (the vetoes hold there too); else this raises `exc` again
            chosen = self._wait_in_run(exc, vetoes)
        if task_profile is None or chosen.profile_name != self._select().profile_name:
            # the run's profile moves; a task's own profile that limited leaves it as it is
            self._selected = chosen if not vetoes else _with_constraints(chosen, (), drop=vetoes)
        kind = signal.kind if signal else limit.status if isinstance(limit, RunResult) else "rate_limit"
        detail = signal.raw_excerpt if signal is not None and kind in STALL_KINDS else None
        self._previous_attempt = PreviousAttempt(previous.profile_name, kind, task, detail=detail)
        return self._select()

    def _job_remaining_s(self) -> float | None:
        """Seconds of the CI job left before the soft deadline; None when the budget is unknown (L4-IMP-012)."""
        s = self.services
        return job_remaining_s(self.cfg, s.app.environ, s.factory.now(), self._waits.began)

    def _wait_in_run(self, exc: WaitingCapacity, constraints: tuple[Constraint, ...] = ()) -> Selected:
        """L4-AVL-011: every implementer left is cooling and the earliest cool-down ends within
        `availability.wait_in_run`, so the run sleeps until then and selects again (the step goes on from its last
        checkpoint, like after a fallback). Not within `wait_in_run_max_total` of the run, nor the job's remaining time:
        `exc` is raised again and the unit parks (exit 12). A selection that fails again may be waited for too.
        `constraints` are a move's veto of the running task (L4-IMP-094 D1)."""
        s, cfg = self.services, self.cfg.availability
        while True:
            now = s.factory.now()
            seconds = math.ceil((exc.retry_after - now).total_seconds())
            left = self._job_remaining_s()
            if (
                not 0 < seconds <= duration_seconds(cfg.wait_in_run)
                or self._waits.waited_s + seconds > duration_seconds(cfg.wait_in_run_max_total)
                or (left is not None and seconds > left)
            ):
                raise exc
            cooling = next(
                (c for c in s.factory.availability.cooldowns.entries(now) if c.until == exc.retry_after), None
            )
            profile, kind = (cooling.profile, cooling.kind) if cooling else (self._select().profile_name, "cooldown")
            logging.getLogger("l4").info("waiting %ds for %s (%s)", seconds, profile, kind)
            s.factory.sleep(seconds)
            self._waits.waited_s += seconds
            s.ledger.append("availability.wait_in_run", profile=profile, waited_s=seconds, kind=kind)
            try:
                return s.factory.for_role("implementer", s.ref.id, constraints=constraints)
            except WaitingCapacity as again:
                exc = again

    def _escalate(self, wb: Workbench, request: EscalationRequest) -> Workbench | str:
        """The hook of `run_task` (escalate-and-note D4): a profile has failed `escalate_after` attempts of a phase, so
        the next usable profile of the chain takes the phase. The workbench is rebuilt because the sandbox's login and
        the trailers follow the profile; the baselines are gate results and carry over. A string is why there is no
        move; the task stays on its profile. The run's profile (`_selected`) does not change."""
        chosen = self._escalation_profile(request)
        if isinstance(chosen, str):
            return chosen
        fresh = self._workbench(selected=chosen)
        fresh.baselines, fresh.static_baselines, fresh.gate_peak = wb.baselines, wb.static_baselines, wb.gate_peak
        fresh.previous_attempt = PreviousAttempt(
            request.profile, None, request.task, why="escalation", phase=request.phase, failures=request.failures
        )
        return fresh

    def _escalation_profile(self, request: EscalationRequest) -> Selected | str:
        """The selection step of `_escalate`, also the fix loop's (`ctx.shared["escalate"]`, fix-unit-escalate D2): the
        next usable profile after `request.profile` that has not used its `escalate_after` share, else the first that
        has an attempt left (two passes, L4-IMP-094 D1), which becomes the running task's own profile
        (`_task_selected`), or why there is none. The caller builds the workbench, because a fix
        unit's differs from the unit's."""
        used = list(self._refold().profiles_used.get("implementer", ()))
        if request.profile not in used:
            used.append(request.profile)
        keeper = independence_keeper(self.cfg, used, self.services.factory.routed)
        cfg, factory, unit = self.cfg.implementer, self.services.factory, self.services.ref.id
        chain = self.cfg.roles.implementer
        try:
            # pass 1: a profile that used its `escalate_after` share is passed over while a later one can take the step
            chosen = factory.next_profile(
                "implementer", unit, request.profile,
                constraints=(used_constraint(request, cfg.escalate_after, cfg.max_task_attempts), keeper),
            )  # fmt: skip
        except RoleUnavailable as exc:
            after = chain[chain.index(request.profile) + 1 :] if request.profile in chain else []
            if not any(name in after and n < cfg.max_task_attempts for name, n in request.used):
                return str(exc)  # pass 1 passed over no profile with an attempt left: pass 2 would end the same way
            try:  # pass 2: nothing after it can, so a used profile with attempts left takes the step (D1)
                chosen = factory.next_profile(
                    "implementer", unit, request.profile,
                    constraints=(spent_constraint(request, cfg.max_task_attempts), keeper),
                )  # fmt: skip
            except RoleUnavailable as again:
                return str(again)
        # a limit in this task selects again from the chain's start (`Factory.on_limit`) with the veto of pass 2,
        # which `switch_profile` adds: a profile that used its `escalate_after` share may take the step back, a spent
        # one never does
        chosen = replace(chosen, request=SelectionRequest("implementer", unit, None, (keeper,)))
        self._task_veto = (request.task, spent_constraint(request, cfg.max_task_attempts))
        self._task_selected = chosen
        return chosen

    def _escalation_ended(self) -> None:
        """A fix unit's task is over: its own profile and a move's veto end with it, as in the unit loop's `finally`."""
        self._task_selected = None
        self._task_veto = None

    def _fall_back(self, exc: RoleLimit, wb: Workbench, task: str | None = None) -> Workbench:
        """A limit in the middle of a task (agent-factory 1.25, implementer-tdd-loop 2.25): the cool-down is recorded
        and the next profile of the chain is selected, or `WaitingCapacity` parks the unit. The task goes on from its
        last checkpoint in a fresh session: what the limited step left in the checkout is discarded, a red commit
        stays (`run_task` resumes at green). The workbench is rebuilt because the sandbox's visible login and the
        commit trailers follow the selected profile; the baselines are gate results and carry over."""
        self._record_limit(exc)
        wb.discard_changes()
        log.warning("%s: %s hit a limit (%s); moving on", self.services.ref.id, self._select().profile_name, exc)
        self.switch_profile(exc.result, task)
        fresh = self._workbench()
        fresh.baselines, fresh.static_baselines, fresh.gate_peak = wb.baselines, wb.static_baselines, wb.gate_peak
        return fresh

    def _close_parents(self, wb: Workbench) -> None:
        """Only leaves run; a parent closes when no required descendant is open. One whose descendants are all
        optional is complete without any step, and is closed here, before the next step is selected, in a commit of
        its own (L4-KSP-001). Nothing happens when no parent is closable, which is the usual case."""
        s = self.services
        closed = tick_completed_parents(s.provider, s.ref)
        if not closed:
            return
        base = wb.head()
        for key in closed:  # before the commit, like `task.done`: a kill after it cannot lose the record
            s.ledger.append("task.done", task=key, base=base, parents=[], notes="", closed="no open required task")
        sha = wb.commit(
            f"chore({s.ref.name}): close {', '.join(closed)} with no required task open [skip ci]",
            task=closed[0], attempt=1, phase="close", tdd=None,
        )  # fmt: skip
        log.info("%s: closed %s (no required descendant open) at %s", s.ref.id, ", ".join(closed), sha[:8])
        wb.push()

    def _events(self) -> list[LedgerEvent]:
        return self._ledger().events

    def _stopped_section(
        self, phase: str, reason: str, *, feedback: bool = False, reason_code: str | None = None
    ) -> str:
        """Redacted, like the capacity section: the reason can quote a test's error line, and the note goes to the
        forge as it is."""
        s = self.services
        section = halted_section(
            phase, reason, s.ref.id, f"{self.cfg.forge.labels_prefix}resume", feedback=feedback, reason_code=reason_code
        )
        return s.app.redactor.redact_text(section)

    def _halt(self, code: str, detail: str, *, cap: int = 300) -> ExitCode:
        """The halted edge (L4-OPS-005): `code` is one of D5's (`max_task_attempts`, `unselectable_task`,
        `baseline_failed`, `secret_in_push`, `planted_link`, `fix_records`, `deadline_repeated`), `detail` the person's
        text. Both go in the `phase.changed`; the log line, `exit_reason` and the note headline use the detail. The
        `exit_reason` and the recorded detail are cut at `cap` characters (a text whose tail the person needs, as the
        `l4 retry` command of `deadline_repeated`, asks for more)."""
        log.error("%s halted: %s", self.services.ref.id, detail)
        self._exit_reason = self._exit_reason or f"halted: {detail}"[:cap]
        self._notes = _sections(self._stopped_section("halted", detail))  # the halting run's last sync writes it
        edge = self._go(Trigger.BREAKER_OR_BUDGET, reason=code, detail=detail[:cap])
        return ExitCode(edge.exit_code if edge.exit_code is not None else ExitCode.HALTED)

    def _verify(self, phase: Phase) -> ExitCode | None:
        verify = self.services.hooks.verify
        if verify is None:
            log.info("%s: all tasks done; stopping at implemented (no verify hook; M1: verifier)", self.services.ref.id)
            return ExitCode.OK
        if phase is Phase.IMPLEMENTED:
            self._go(Trigger.VERIFICATION_STARTED)
        if consecutive_verifier_errors(self._events()) >= VERIFIER_ERROR_LIMIT:  # the escalation did not get written
            return self._escalate_verifier()
        last = self._refold().last_verdict
        deadline.check(  # a round that does not fit is not started (L4-IMP-067): the unit stays `verifying`
            "verify", None, None, last.round + 1 if last else 1, read_events=self._events,
            gates_timeout_s=duration_seconds(self.cfg.gates.timeout),
        )  # fmt: skip
        try:
            with deadline.timed(self.services.ledger.append):
                trigger = verify(self._ctx)  # an exception leaves the phase at `verifying`
        except BaseMergeConflict as exc:  # step 0 could not merge the base (M1: exit 1 until a human merges it)
            self._notes = _sections(base_conflict_section(exc, self.services.names.branch))
            self._sync_mirror()
            # the unit's exit 1, not the run's: it repeats on every run until a human merges, and an exception here
            # would stop every unit sorted after this one (SPEC 2: several units give the most severe exit code)
            log.error("%s: %s", self.services.ref.id, exc)
            branch = self.services.names.branch
            self._exit_reason = f"base merge conflict: merge {exc.base} into {branch} by hand and push"
            return ExitCode.INTERNAL_ERROR
        except Exception as exc:
            if isinstance(exc, (RoleUnavailable, RoleLimit, SecretInPush, L4Exit)):
                raise  # a missing role is exit 12, a secret exit 13, an L4Exit has its own code: none is a crash
            first = (str(exc).splitlines() or [""])[0]
            self.services.ledger.append("verify.error", error=type(exc).__name__, message=first[:200])
            if consecutive_verifier_errors(self._events()) >= VERIFIER_ERROR_LIMIT:
                log.error("%s: the verifier failed again: %s: %s", self.services.ref.id, type(exc).__name__, first[:99])
                return self._escalate_verifier()
            raise
        if (notes := self._ctx.shared.pop("notes", None)) is not None:  # the verdict questions' sticky section
            self._notes = notes
        # (code, detail) of every escalation the fix loop decides (L4-OPS-005, D5); a verify hook that sets none (an
        # older or a test hook) gets the generic text and no code
        escalation = self._ctx.shared.pop("escalation", None)
        code, why = escalation if escalation else (None, "verification failed (see verification.md)")
        if trigger is Trigger.VERIFY_FAIL_EXHAUSTED:
            at_feedback = code == FEEDBACK_ROUNDS_EXHAUSTED
            stopped = self._stopped_section("escalated", why, feedback=at_feedback, reason_code=code)
            self._notes = (stopped, *(self._notes or ()))
        cap = 600 if code == CI_NOT_FIXED else 300  # the CI excerpt is the evidence of that cause (L4-OPS-023)
        edge = self._go(trigger, **({"reason": code, "detail": why[:cap]} if escalation else {}))
        if edge.target is Phase.ESCALATED:
            log.error("%s escalated: %s", self.services.ref.id, why)
            self._exit_reason = f"escalated: {why}"[:cap]
        if edge.target is Phase.FIXING and self.services.hooks.fix is not None:
            return None  # SPEC 12.0 "10 or 0": the fix loop goes on in this run (D2)
        return None if edge.exit_code is None else ExitCode(edge.exit_code)

    def _escalate_verifier(self) -> ExitCode:
        """L4-VER-010: the third internal verifier error in a row ends in `escalated` (exit 13); the verifier is not
        called a fourth time."""
        detail = f"{VERIFIER_ERROR_LIMIT} consecutive internal verifier errors (see the ledger)"
        self._notes = _sections(self._stopped_section("escalated", detail))
        edge = self._go(Trigger.VERIFY_FAIL_EXHAUSTED, reason=VERIFIER_ERRORS, detail=detail)
        log.error("%s escalated: %s", self.services.ref.id, detail)
        self._exit_reason = f"escalated: {detail}"
        return ExitCode(edge.exit_code if edge.exit_code is not None else ExitCode.HALTED)

    def _fix(self) -> ExitCode | None:
        """A unit in `fixing`: run the open fix unit's tasks. None: they are done and the unit is `verifying` again."""
        hook = self.services.hooks.fix
        if hook is None:
            log.error("%s is fixing and there is no fix hook", self.services.ref.id)
            self._exit_reason = "halted: the unit is fixing and there is no fix hook"
            return ExitCode.HALTED
        outcome = hook(self._ctx)
        if outcome.status == "done":
            self._go(Trigger.FIX_UNIT_DONE)
            return None
        if outcome.status == "halt":
            # the fix loop gives the text only: its own task limit names itself, every other halt is a record of the
            # fix unit that cannot be used (no open fix unit, not a fix unit of this one, unselectable task)
            code = outcome.code or ("max_task_attempts" if "max_task_attempts" in outcome.reason else "fix_records")
            return self._halt(code, outcome.reason)
        self._notes = _sections(outcome.section)
        self._refold()
        self._sync_mirror()
        log.info("%s: fix unit questions open: %s", self.services.ref.id, ", ".join(outcome.question_ids))
        return ExitCode.AWAITING_HUMAN

    def _legacy_round(self) -> int | None:
        return legacy_round(self.state, self._questions())

    def _raise_legacy_verdicts(self, round_no: int) -> ExitCode:
        """A NEEDS_HUMAN round that an older harness left without verdict questions (SCN-VER-47): raise them from the
        round's stored findings, commit them like any question, and wait for the human. No agent step, no judge."""
        from l4.verifier.legacy import raise_legacy_verdicts

        ids = raise_legacy_verdicts(self._ctx, round_no, self.state.verdicts_consumed, self.state.verdicts_raised)
        log.warning(
            "%s: round %d ended NEEDS_HUMAN without verdict questions (an earlier harness); raised %s",
            self.services.ref.id, round_no, ", ".join(ids) or "none",
        )  # fmt: skip
        self._refold()
        self._commit_questions("verdict questions")
        self._notes = _sections(verdict_section(self._ctx, self.state.verdicts_consumed, self.state.verdicts_raised))
        self._sync_mirror()
        return ExitCode.AWAITING_HUMAN

    def _verdicts_ready(self) -> list[str]:
        """The verdict questions to consume when every one of them is validly answered; none while one is still open
        or its answer is invalid (the sticky note asks for a fix)."""
        file = self._questions()
        status = verdict_status(file, self.state.verdicts_consumed, raised=self.state.verdicts_raised)
        return list(status.ready) if status.ready and not status.open and not status.invalid else []

    def _hand_off(self) -> ExitCode:
        handoff = self.services.hooks.handoff
        if handoff is None:
            log.info("%s: verified; no handoff hook", self.services.ref.id)
            return ExitCode.OK
        if handoff(self._ctx) is False:
            log.warning("%s: verified; the hand-off hook did nothing, so the unit stays verified", self.services.ref.id)
            return ExitCode.OK
        self._notes = ()  # in review: nothing waits for an answer, and the note says how to ask for changes (D12)
        edge = self._go(Trigger.HAND_OFF_PUSHED)
        return ExitCode(edge.exit_code if edge.exit_code is not None else ExitCode.OK)

    # --- results ----------------------------------------------------------------------------------------------

    def _outcome(self, before: str) -> UnitOutcome:
        state = self._refold()
        tasks = self.services.provider.tasks(self.services.ref)
        profiles: dict[str, str] = {}
        fallback_from: str | None = None
        if self._selected:
            profiles["implementer"] = self._selected.profile_name
            fallback_from = self._selected.fallback_from
        elif used := state.profiles_used.get("implementer"):  # a run that selects none (it resumed at verifying)
            profiles["implementer"] = used[-1]
            fallback_from = state.fallback_from.get("implementer")
        profiles |= {role: used[-1] for role in ("clarifier", "s1_judge") if (used := state.profiles_used.get(role))}
        if fallback_from:
            profiles["fallback_from"] = fallback_from
        return UnitOutcome(
            unit=self.services.ref.id, phase_before=before, phase_after=state.phase or "none",
            tasks=TaskCounts(done=sum(t.done for t in required(tasks)), total=len(required(tasks))),
            open_questions=list(state.questions.open),
            verdict=state.last_verdict.verdict if state.last_verdict else None, profiles=profiles,
            cost_usd=state.cost_usd, iteration=state.iteration, retry_after=state.retry_after,
            pr_url=app_forge_urls(self.services.app, self.cfg).expand(state.pr) if state.pr else None,
            exit_reason=self._exit_reason,
        )  # fmt: skip

    def close(self, exit_code: int, *, failing: bool) -> None:
        """End the run's ledger and commit and push its last lines, so the unit branch always carries the full
        ledger. Once H is pushed the branch is the merge request head and stays at H: the run's file goes to the lock
        ref instead (SCN-CI-18). When the run is already failing, a push error must not hide the original one."""
        ledger = self.services.ledger
        if (tamper := ledger.restore_if_tampered()) is not None:  # an agent step that died early never restored
            ledger.append("guard.violation", path=self._ledger_rel(), rule="run ledger", action="restored",
                          **tamper.fields())  # fmt: skip
        if cancel.is_cancelled():  # W-D2: keep the evidence locally, push nothing, write nothing to the forge
            ledger.append("run.cancelled", signal=cancel.signum())
            ledger.append("lock.released")
            ledger.finish(exit_code)
            log.warning("%s: run cancelled; the final ledger is not pushed", self.services.ref.id)
            return
        ledger.append("lock.released")
        reason = self._exit_reason if exit_code == ExitCode.CONTINUE else None
        ledger.finish(exit_code, reason=reason if reason and reason.startswith("soft deadline:") else None)
        if self.state.phase in _AFTER_HAND_OFF or self._ctx.shared.get(H_PUSHED):  # H pushed, phase not yet moved
            self._publish_pending(failing=failing)
            return
        if self._push_failed:  # the branch push was refused during the run: a second attempt only repeats the error
            log.warning("final ledger not pushed: the push of the unit branch already failed in this run")
            self._publish_failed_tail()  # L4-RACE-002: the run still ends on the forge, in the lock ref
            return
        if not self._worth_pushing():
            return
        try:
            self._commit_ledger()
            self.push()
        except Exception as exc:
            first = (str(exc).splitlines() or [type(exc).__name__])[0]  # one line: read the original error
            self._push_failure = self._push_failure or self.services.app.redactor.redact_text(first)
            self._publish_failed_tail()  # L4-RACE-002: the commits stay here, the run's end and costs do not
            if not failing:
                raise
            log.error("could not push the final ledger: %s", self.services.app.redactor.redact_text(first))

    def _pending_ledger(self, run_id: str) -> PendingLedger:
        s = self.services
        return PendingLedger(
            s.git, lock_ref=s.names.lock_ref, unit=s.ref.id, run_id=run_id,
            fetch_config=fetch_auth_config(self.cfg, s.app.environ),
            push_config=self._forge.push_config if self._forge else (),
        )  # fmt: skip

    def _unpublished(self) -> dict[str, Path]:
        return unpublished_files(self.services.names.unpublished_dir)

    def _publish_unpublished(self) -> None:
        """The tails that earlier runs could not publish (the lock ref refused the push) exist nowhere else, so they
        go first. A failure here is only logged: this run's own publish reports a lock ref that cannot be written."""
        s = self.services
        origin = origin_url(s.app.repo, s.app.environ)
        repo_path = normalize_remote(origin).partition("/")[2] if origin else None
        adopt_legacy(
            cache_root(s.app.environ, repo=s.app.repo) / UNPUBLISHED_DIR / s.ref.framework.value / s.ref.name,
            s.names.unpublished_dir, repo_key=s.names.repo_key, repo_path=repo_path or None,
        )  # fmt: skip
        for run_id, path in self._unpublished().items():
            try:
                self._pending_ledger(run_id).publish(path)
            except Exception as exc:  # noqa: BLE001 - kept for the next run, which tries again
                first = (str(exc).splitlines() or [type(exc).__name__])[0]
                redacted = self.services.app.redactor.redact_text(first)
                log.warning("the pending ledger of %s is still not published: %s", run_id, redacted[:200])
                continue
            path.unlink(missing_ok=True)

    def _publish_failed_tail(self) -> None:
        """L4-RACE-002: the push of the unit branch failed, so the run's commits stay here and its events since the last
        push describe work the forge never got. The lock ref gets only what `failed_push_tail` keeps: the events the
        branch has, the money spent and the run's end (with the reason). Never raises: the run is already failing."""
        s = self.services
        local = ledger_path(s.ref.path, s.app.run_id)
        try:
            data = read_regular_file(local, limit=MAX_LEDGER_FILE_BYTES)
            pushed = s.git.run_bytes("show", f"refs/remotes/origin/{s.names.branch}:{self._ledger_rel()}", check=False)
            failure = app_forge_urls(s.app, self.cfg).scrub(self._push_failure or "")  # L4-OBS-002: git names the host
            reason = f"the push of the unit branch failed: {failure}"[:400]
            with tempfile.TemporaryDirectory(prefix="l4-tail-") as scratch:
                tail = Path(scratch) / local.name
                tail.write_bytes(failed_push_tail(data, pushed, reason))
                self._publish_pending(failing=True, run_file=tail)
        except (OSError, UnsafeFile, GitError) as exc:
            log.error("could not publish the pending ledger: %s", s.app.redactor.redact_text(str(exc))[:200])

    def _publish_pending(self, *, failing: bool, run_file: Path | None = None) -> None:
        s = self.services
        run_file = run_file or ledger_path(s.ref.path, s.app.run_id)
        try:
            self._pending_ledger(s.app.run_id).publish(run_file)
        except GitError as exc:  # one explained error (exit 3 for a credential problem), never a git traceback
            error: Exception = explain_push_failure(
                exc, branch=s.names.lock_ref, token_env=self.cfg.forge.token_env, environ=s.app.environ,
                redact=s.app.redactor.redact_text, platform=push_platform(self.cfg, s.app.environ, s.git.repo),
            )  # fmt: skip
        except Exception as exc:
            error = exc
        else:
            return
        try:
            keep_unpublished(s.names.unpublished_dir, run_file)
        except OSError as exc:
            log.warning("the pending ledger of %s could not be kept for the next run: %s", s.app.run_id, exc)
        if not failing:
            raise error
        first = (str(error).splitlines() or [type(error).__name__])[0]
        log.error("could not publish the pending ledger: %s", s.app.redactor.redact_text(first))

    def _worth_pushing(self) -> bool:
        """A run that only got as far as intake, readiness or a capacity wait, changed nothing and has no branch yet
        must not create one: the branch would freeze today's copy of the spec (base merges are M1: state-vcs-locks
        1.27), and the unit would never see the human's next fix to it. The intake lint's own commit does not count:
        `_start` is moved past it."""
        git = self.services.git
        if git.rev_parse("HEAD") != self._start:
            return True
        if git.rev_parse(f"refs/remotes/origin/{self.services.names.branch}") is not None:
            return True
        return self.state.phase not in (None, Phase.INTAKE, Phase.READY, Phase.WAITING_CAPACITY, Phase.REJECTED)

    def _ledger_rel(self) -> str:
        s = self.services
        return ledger_path(s.ref.path, s.app.run_id).resolve().relative_to(s.worktree.resolve()).as_posix()

    def _commit_ledger(self) -> None:
        s = self.services
        rel = self._ledger_rel()
        s.git.run("add", "--", rel)
        if s.git.run("diff", "--cached", "--quiet", check=False).returncode == 0:
            return
        phase = self.state.phase or "intake"
        trailers = CommitTrailers(
            unit=s.ref.id, run_id=s.app.run_id, iteration=max(self.state.iteration, 1), phase=phase
        )
        subject = f"chore({s.ref.name}): {self._commit_what} [skip ci]"
        s.git.commit(subject, trailers)  # a checkpoint: never the head of a review


def write_accepted_carrier(unit_dir: Path, plan_id: str, items: Sequence[Mapping[str, object]]) -> bool:
    """The carrier of accepted review findings (L4-YOLO-028, design D8): `<unit folder>/.l4/review-accepted.json`,
    sorted keys and a final newline, so an unchanged payload is the same bytes. No items and no file: nothing is
    written; no items and a file: it is rewritten as an empty `items` list (a later activation without
    acceptances). True when the file was written."""
    reject_symlinks(unit_dir, ".l4")  # UnsafeFile: a linked `.l4` would redirect the read, the mkdir and the write
    # (a link in the file's own place is replaced below, never followed)
    path = unit_dir / ACCEPTED_FILE
    if not items and not (path.exists() or path.is_symlink()):
        return False
    payload = {"schema": ACCEPTED_SCHEMA, "plan": plan_id, "items": [dict(i) for i in items]}
    data = (json.dumps(payload, sort_keys=True, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    try:
        if read_regular_file(path, limit=len(data) + 1) == data:
            return False
    except FileNotFoundError:
        pass
    except UnsafeFile:  # a symlink, a directory or an oversized file in its place: replaced, never followed
        if path.is_symlink() or path.is_file():
            path.unlink()
        else:
            raise
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(path, data)
    return True


def _busy(snapshot_phase: str | None, ref: UnitRef) -> UnitRunResult:
    phase = snapshot_phase or "none"
    log.info("%s is locked by another run: skipped", ref.id)
    reason = "skipped: the unit is locked by another run"
    outcome = UnitOutcome(unit=ref.id, phase_before=phase, phase_after=phase, exit_reason=reason)
    return UnitRunResult(outcome, ExitCode.OK, busy=True)


def _refuse_stopped(
    app: AppContext, state: UnitState, ref: UnitRef, edit: SpecEdit | None = None
) -> UnitRunResult | None:
    """`l4 run --unit` on a `halted` or `escalated` unit (L4-OPS-010, SCN-OPS-17, design D10): exit 13 with the recorded
    cause and the command that moves the unit. Nothing else happens: no lease, worktree, ledger line, commit, push or
    label sync, because a rerun cannot move the unit and its own side effects (a halt note, a ledger push) hid the
    cause it was asked about. `l4 resume` and `l4 retry` pass a reason and do not come here. A unit with a person's spec
    edit after the stop is not refused: the run takes `spec_edited` (L4-OPS-014). An `abandoned` unit (its MR was closed
    without a merge) is refused the same way and told `l4 restart` (L4-OPS-009, review L4)."""
    phase = state.phase
    own: str | None = None
    if phase == Phase.ABANDONED.value:
        detail = app.redactor.redact_text(state.halt_detail or "the merge request was closed without a merge")
        next_step = f"l4 restart --unit {ref.id} --reason TEXT"
    elif phase in (Phase.HALTED.value, Phase.ESCALATED.value) and edit is None:
        detail = app.redactor.redact_text(state.halt_detail or state.halt_reason or "no cause was recorded")
        own = way_out(ref.id, state.halt_reason) if phase == Phase.ESCALATED.value else None
        next_step = own or f"l4 retry --unit {ref.id} --reason TEXT"
    else:
        return None
    log.error("%s %s: %s", ref.id, phase, detail)
    log.error("Next: %s", next_step)
    if own is not None:  # the unit's own way out is whole: a cut would lose the command that ends it (L4-VER-044)
        cut = 600 if state.halt_reason == CI_NOT_FIXED else 150  # the CI excerpt is the evidence of that cause
        reason = f"{phase}: {detail[:cut]}. Next: {next_step}"
    else:
        reason = f"{phase}: {detail}. Next: {next_step}"[:300]
    return UnitRunResult(
        UnitOutcome(unit=ref.id, phase_before=phase, phase_after=phase, exit_reason=reason), ExitCode.HALTED
    )


def run_unit_in_worktree(
    app: AppContext,
    cfg: L4Config,
    git: Git,
    provider: SpecProvider,
    ref: UnitRef,
    *,
    adapters: Mapping[str, AgentAdapter] | None = None,
    hooks: Hooks | None = None,
    resume_reason: str | None = None,
    resume_signal: str | None = None,
    resume_by: str | None = None,
    resume_actor: tuple[str, str | None] | None = None,
    resume_extend_fix_rounds: int | None = None,
    resume_extend_feedback_rounds: int | None = None,
    resume_event: str = "unit.resumed",
    resume_trigger: Trigger | None = Trigger.RESUMED,
    resume_what: str = "resume",
    resume_close_fix_unit: str | None = None,
    note_task: str | None = None,
    note_fix_unit: str | None = None,
    take_spec_edit: bool = True,
    waits: RunWaits | None = None,
    accepted: tuple[str, tuple[Mapping[str, object], ...]] | None = None,
    activated: tuple[str, str] | None = None,
) -> UnitRunResult:
    """Lease, worktree, ledger, services, `run_unit` (or `resume` when `resume_reason` is given), then the final
    ledger commit. Order matters: the worktree is deleted and recreated by `ensure`, so it is only touched once the
    lease is held. `resume_event`, `resume_trigger` and `resume_what` make the resume an `l4 retry` (L4-OPS-001,
    `Orchestrator.resume`); `resume_close_fix_unit` is the retry of a `fixing` unit (L4-VER-095).
    `note_task` and `note_fix_unit` bind a person's note to the halted task (L4-OPS-018).
    `take_spec_edit=False` (`l4 verify`) leaves a person's spec edit for the next `l4 run`.
    `waits`: what the run's earlier units waited for a cool-down (L4-AVL-011). `accepted`: the plan id and the accepted
    review items of this unit, from the plan step (L4-YOLO-028). `activated`: the plan id and the digest of the unit's
    folder as the plan froze it, from the plan step (a task text that matches it is a reviewed text)."""
    preflight_run_config(app, cfg)  # exit 2 before the lease, the worktree and any probe
    names = UnitNames.for_unit(
        ref.id, branch_prefix=cfg.forge.branch_prefix, cache=cache_root(app.environ, repo=app.repo),
        repo_key=repository_key(app.repo, app.environ),
    )  # fmt: skip
    relative = provider.unit_dir(ref).resolve().relative_to(app.repo.resolve())
    snapshot = load_snapshot(provider, git, ref, branch_prefix=cfg.forge.branch_prefix)
    if resume_reason is None and (stopped := _refuse_stopped(app, snapshot.state, ref, snapshot.spec_edit)) is not None:
        return stopped  # before the lease, the worktree and the ledger: a stopped unit costs a run nothing (L4-OPS-010)
    lease = LocalFileLease(names.flock_path, unit=ref.id, run_id=app.run_id, job=app.environ.get("CI_JOB_ID"))
    opened: dict[str, Path] = {}

    trace = ProgressTrace(project_web_url(app.environ, cfg.forge.gitlab.api_url, cfg.forge.gitlab.project))
    unit_git = git.at(app.repo)  # this unit's own listeners: the console shows its commits and pushes
    unit_git.on_commit, unit_git.on_push = trace.commit, trace.pushed

    def open_writer() -> LedgerWriter:
        manager = WorktreeManager(
            git, base_branch=cfg.forge.base_branch, branch_prefix=cfg.forge.branch_prefix,
            fetch_config=fetch_auth_config(cfg, app.environ), cache=cache_root(app.environ, repo=app.repo),
        )  # fmt: skip
        tree = manager.ensure(names)
        unit_dir = tree.path / relative
        if not unit_dir.is_dir():
            raise UnknownUnit(f"{ref.id} is not in {cfg.forge.base_branch} or on its unit branch")
        opened["worktree"] = tree.path
        summary = step_summary_for(app.environ)  # the GitHub job summary: one line for each task that ends (L4-OBS-005)
        return LedgerWriter.open(
            unit_dir, ref.id, app.run_id, redactor=app.redactor, command="run", branch=names.branch,
            repository_key=names.repo_key, base=tree.head, source=tree.source,
            iteration=snapshot.state.iteration + 1,  # this run's own count (P6)
            observers=[trace, *([summary] if summary else [])], file_filter=app_forge_urls(app, cfg).scrub,
            **_job_facts(cfg, app.environ), **_gate_facts(app.environ), **run_environment(app.environ),
        )  # fmt: skip

    writer = acquire_for_run(lease, open_writer)
    if writer is None:
        return _busy(snapshot.state.phase, ref)
    if waits is not None:
        waits.started.add(ref.id)  # `run.started` is written: a plan tells this run from one that never began
    code: int = ExitCode.INTERNAL_ERROR
    failed = True
    orchestrator: Orchestrator | None = None
    try:
        services = build_services(
            app, cfg, git=unit_git, names=names, worktree=opened["worktree"], ledger=writer,
            adapters=adapters, hooks=hooks, sandbox=resume_reason is None,  # a resume runs no agent and no gate
        )  # fmt: skip
        orchestrator = Orchestrator(
            cfg, services, waits, take_spec_edit=take_spec_edit, accepted=accepted, activated=activated
        )
        result = (
            orchestrator.run_unit()
            if resume_reason is None
            else orchestrator.resume(
                resume_reason,
                signal=resume_signal,
                by=resume_by,
                actor=resume_actor,
                extend_fix_rounds=resume_extend_fix_rounds,
                extend_feedback_rounds=resume_extend_feedback_rounds,
                event=resume_event,
                trigger=resume_trigger,
                what=resume_what,
                note_task=note_task,
                note_fix_unit=note_fix_unit,
                close_fix_unit=resume_close_fix_unit,
            )
        )
        code, failed = result.exit_code, False
        if resume_reason is None:
            try:
                result = replace(result, idle=orchestrator.idle_run())
            except Exception:  # noqa: BLE001 - a plan may then count an idle run: the run limit stays the brake
                log.warning("%s: whether the run was idle could not be read", ref.id, exc_info=True)
        return result
    except BaseException as exc:
        code = classify_exception(exc)[0] if isinstance(exc, Exception) else ExitCode.INTERNAL_ERROR
        if isinstance(exc, cancel.RunCancelled):
            code = ExitCode.CANCELLED
        raise
    finally:
        try:
            if orchestrator is not None:
                orchestrator.close(code, failing=failed)
            else:  # no sandbox, or the unit is missing: nothing ran, so nothing is committed
                writer.append("lock.released")
                writer.finish(code)
        finally:
            lease.release()


def run_command(
    app: AppContext,
    *,
    units: tuple[str, ...] = (),
    max_units: int | None = None,
    time_budget: str | None = None,
    dry_run: bool = False,
    probe: bool = False,
    no_fetch: bool = False,
    adapters: Mapping[str, AgentAdapter] | None = None,
) -> CommandResult:
    """`l4 run`: the named units, or every unit with something to do; sequential; the most severe exit code.
    `adapters` replaces registry entries by adapter name (`l4 simulate` runs the scripted agents this way)."""
    if time_budget:
        raise L4Exit(ExitCode.USAGE_ERROR, "run: --time-budget not yet implemented (M1: implementer-tdd-loop)")
    if probe and not dry_run:
        raise L4Exit(ExitCode.USAGE_ERROR, "run: --probe needs --dry-run")  # else a CI line would pass and do nothing
    if dry_run:
        from l4.sim.dryrun import run_dry  # imported here: the dry run imports this module's ACTIONABLE

        return run_dry(app, units=units, probe=probe, no_fetch=no_fetch)
    if stop := early_pin_stop(
        app.repo, app.environ, command="run", config_path=app.config_path
    ):  # L4-IMP-072: before the config
        return CommandResult(stop.exit_code, relay=stop.relay)
    app, cfg = load_app_config(app)
    clock = services_module.SystemClock()  # looked up here so tests can control it
    began = clock.now()  # the run's start: the job budget the plan step may wait with counts from the job's start
    if warning := stale_pin_stop(cfg, app.repo, app.environ):  # L4-ADO-005: the harness is not the base's pin
        print(app.redactor.redact_text(warning), file=sys.stderr)
        return CommandResult(ExitCode.OK, relay=late_label(app.environ, cfg.forge.base_branch))
    if copy_warning := default_copy_warning(cfg, app.repo, app.environ):  # L4-IMP-074: the base's run names it
        print(app.redactor.redact_text(copy_warning), file=sys.stderr)
    preflight_run_config(app, cfg)
    if not in_ci_job(app.environ) and (refusal := sandbox_refusal(cfg.sandbox, app.environ, app.repo)):
        log.error("%s", app.redactor.redact_text(refusal))  # L4-SEC-041: exit 3 before the refresh, a lease, a worktree
        return CommandResult(ExitCode.DOCTOR_FAILED)
    if refusal := too_short(cfg):  # L4-IMP-076: before the follow-ups, the plan step and any unit
        raise L4Exit(ExitCode.USAGE_ERROR, refusal)
    if warning := shortens_job(cfg, job_timeout(app.environ, read_workflow(app.repo))):  # L4-IMP-077
        log.warning("%s", app.redactor.redact_text(warning))
    _log_gate_env(app.environ)
    require_framework(cfg, app.repo)
    git = Git(app.repo, environ=app.environ)
    refresh_refs(app, cfg, git, fetch=not no_fetch, stop_hint=RUN_NEEDS_FORGE_HINT)
    providers = list(providers_for(cfg, app.repo, app.environ))
    found = discover(cfg, git, providers, units)
    made: list[FollowUpMade] = []
    failure: ExitCode | int = ExitCode.OK
    try:  # merged units' feedback becomes units (L4-FBK-010); a failure here is the next run's to retry, not the units'
        made = perform_follow_ups(app, cfg, git, [s for _, s in found])
    except Exception as exc:  # noqa: BLE001 - classified: the exit code of the run, after the other units ran
        failure = classify_exception(exc)[0]
    if made:
        found = discover(cfg, git, providers, units)  # the new units are on their own branches now
    try:
        step = yolo_step(
            app, cfg, git, found, adapters=adapters,
            all_units=(lambda: discover(cfg, git, providers, ())) if units else None, read_only=bool(units),
            budget=(lambda: job_remaining_s(cfg, app.environ, clock.now(), began))
            if in_ci_job(app.environ) else None,
        )  # delivery plans (L4-YOLO-010, L4-YOLO-012, L4-YOLO-013: the budget)  # fmt: skip
    except Exception as exc:  # noqa: BLE001 - a failing plan step must not fail the units that are in no plan (review #12)
        step = failed_plan_step(app, found, exc, cfg=cfg, git=git)
    for line in step.actions:
        log.info("%s", line)
    snapshots = {s.ref.id: s for _, s in found}
    chosen = without_fix_units(
        [(p, s.ref) for p, s in found if s.source != "archive"], named=units
    )  # an archived unit is only ever a parent of a follow-up
    refused: list[UnitRunResult] = []
    if step.allow is not None:  # a plan holds its units; while one is active nothing else starts (SCN-YOLO-21, -30)
        refused = [_refuse_plan_unit(step, ref) for _, ref in chosen if units and ref.id not in step.allow]
        chosen = [(provider, ref) for provider, ref in chosen if ref.id in step.allow]
    if not units:
        chosen = [
            (provider, ref) for provider, ref in chosen if next_action(facts_of(snapshots[ref.id]))[0] in ACTIONABLE
        ]
    outcomes = [*(_follow_up_outcome(m) for m in made), *(r.outcome for r in refused)]
    refusal_codes = [r.exit_code for r in refused]
    if not chosen:
        log.info("nothing to do: no unit has a next step")  # before any lease, worktree or probe
        result = CommandResult(most_severe([failure, *refusal_codes]), outcomes)
        _start_next_run(app, cfg, step)
        return result
    kiro = cfg.spec.kiro
    if (kiro.write_in_progress_marker or kiro.write_queued_marker) and any(
        ref.framework is Framework.KIRO for _, ref in chosen
    ):
        log.info("spec.kiro.write_in_progress_marker and write_queued_marker are ignored: only `x` is ever written")
    result = run_units(
        app, cfg, git, chosen[: max_units if max_units is not None else None], adapters=adapters,
        accepted=(step.plan_id, step.accepted) if step.plan_id else None,
        activated=(step.plan_id, step.activated) if step.plan_id else None,
        began=began,  # a wait of the plan step counts against the budget
    )  # fmt: skip
    result = replace(
        result,
        code=most_severe([result.code, failure, *refusal_codes]),
        units=[*outcomes, *result.units],
    )
    try:  # a unit the plan dispatched and its run rejected is on the plan ledger before the next run (L4-YOLO-013)
        record_rejections(app, cfg, git, step, result.rejected)
    except Exception as exc:  # noqa: BLE001 - a warning: the run limit still stops a plan that loops
        log.warning("plan: a rejection was not recorded (%s)", app.redactor.redact_text(str(exc)))
    try:  # a unit whose run ended in a failed setup or sandbox (exit 3) stops the plan: no run is chained for it
        record_setup_failures(app, cfg, git, step, result.setup_failed)
        if step.plan_id and step.start_next_run and any(u in (step.allow or ()) for u in result.setup_failed):
            step = replace(step, start_next_run=False)
    except Exception as exc:  # noqa: BLE001 - a warning: the run limit still stops a plan that loops
        log.warning("plan: a failed setup was not recorded (%s)", app.redactor.redact_text(str(exc)))
    try:  # a unit whose run ended before it started waits for the next trigger; one that began clears that wait
        cleared = record_run_starts(app, cfg, git, step, result.not_started, result.began)
        if cleared and not step.start_next_run:
            step = replace(step, start_next_run=True)
        elif (
            step.plan_id
            and step.start_next_run
            and any(u in (step.allow or ()) for u in (*result.not_started, *result.busy) if u not in result.began)
        ):
            # the dispatched unit did not start, or another run holds it: one trigger runs it once; the other run's
            # end or the cron is the next trigger
            step = replace(step, start_next_run=False)
    except Exception as exc:  # noqa: BLE001 - a warning: the run limit still stops a plan that loops
        log.warning("plan: a run that did not start was not recorded (%s)", app.redactor.redact_text(str(exc)))
    try:  # an idle run is not charged and chains no run: the next trigger is the next run (L4-YOLO-014)
        if record_idle_runs(app, cfg, git, step, result.idle) and step.start_next_run:
            step = replace(step, start_next_run=False)
    except Exception as exc:  # noqa: BLE001 - a warning: the run limit still stops a plan that loops
        log.warning("plan: an idle run was not recorded (%s)", app.redactor.redact_text(str(exc)))
    result = continue_left_units(app, cfg, result)
    _start_next_run(app, cfg, merge_next_run(step, result))
    log_artefacts(app.out_dir, app.run_id, artefacts_note(app.environ, cfg.ci.upload_artifacts), in_ci_job(app.environ))
    return result


def _refuse_plan_unit(step: PlanStep, ref: UnitRef) -> UnitRunResult:
    """`l4 run --unit U` for a unit a delivery plan does not let run now (L4-YOLO-010, SCN-YOLO-21): exit 13 with the
    reason, before the lease, the worktree and the ledger, so nothing is written (the way a halted unit is refused,
    `_refuse_stopped`)."""
    tail = step.refusals.get(ref.id) or f"waits for the plan step of this run (plan {step.plan_id})"
    text = f"run: {ref.id} {tail}"
    log.error("%s", text)
    outcome = UnitOutcome(unit=ref.id, phase_before="none", phase_after="none", exit_reason=text[:300])
    return UnitRunResult(outcome, ExitCode.HALTED)


def merge_next_run(step: PlanStep, result: CommandResult) -> PlanStep:
    """The one request of a run for the next run on the base, in this order (L4-DLG-026, L4-IMP-070): the plan's request
    is dropped when a continuation was dispatched or was already queued (it runs the plan step too) or when no step
    started (the next run would find the same lack of time); then a delegate answer adds one request, unless a
    continuation carries it (the continuation run reads the answer too). So an answer in a run in which no step started
    still starts one run, which reads the answer and moves the unit."""
    if result.continuation in ("dispatched", "already_queued") or _no_step_started(result):
        step = replace(step, start_next_run=False)
    if result.continuation not in ("dispatched", "already_queued"):
        step = after_delegate(step, result)
    return step


def after_delegate(step: PlanStep, result: CommandResult) -> PlanStep:
    """A delegate answer (or a pass the soft deadline cut, which is no attempt and not the third in a row for its
    question) is pushed to the unit branch: the next run on the base reads it (L4-DLG-007, L4-DLG-026, D4), in a plan
    and outside one, also when the plan step waited or chained nothing. One request for the whole run, however many
    units were answered; the plan's own request, when it made one, is that same request. An escalation and a deferral
    for a cool-down ask for nothing."""
    if result.delegate_answered and not step.start_next_run:
        return replace(step, start_next_run=True)
    return step


def _start_next_run(app: AppContext, cfg: L4Config, step: PlanStep) -> None:
    """After a plan step that wrote a record and left work, ask the forge for one more run of the harness's CI on the
    base branch (L4-YOLO-012). The answer is logged; a forge that cannot, or an error, is a warning and never a failure
    of the run, like `continue_left_units`."""
    if not step.start_next_run:
        return
    base = cfg.forge.base_branch
    try:
        answer = make_forge(cfg, app.environ, repo=app.repo).start_run(base)
    except ForgeUnavailable:
        log.warning("plan: the next run was not started: no forge token")
        return
    except Exception as exc:  # noqa: BLE001 - a warning, never a failure of the run
        log.warning("plan: the next run was not started (%s)", app.redactor.redact_text(str(exc)))
        return
    log.info("plan: next run on %s: %s", base, answer)


def _follow_up_outcome(made: FollowUpMade) -> UnitOutcome:
    """The merged parent, whose phase did not change, and the follow-up unit its feedback became."""
    reason = f"follow-up {made.follow_up} created on {made.branch} for {', '.join(made.items)}"
    return UnitOutcome(unit=made.parent, phase_before="merged", phase_after="merged", exit_reason=reason)


def _no_step_started(result: CommandResult) -> bool:
    """A unit was handed back and the run's first check deferred its step, so no step started: the time was gone before
    the first one (L4-IMP-070). A stop during a call that is not a step does not count."""
    return bool(result.deferred) and result.first_check_left_s is not None and result.steps_started == 0


def continue_left_units(app: AppContext, cfg: L4Config, result: CommandResult) -> CommandResult:
    """github-parity D4 (L4-GHP-004), L4-IMP-070: once per `l4 run`, when a unit was handed back or left at the soft
    deadline, the run's code is a designed stop (10, 11, 12 or 13: a more severe unit does not hide the leftover),
    `ci.continuation` is `dispatch` and the run is in CI, ask the forge for one more run of the harness's CI on the
    base branch. The answer is logged and recorded in `outcome.json`. No forge, or a forge error, is a warning at most:
    the exit code does not change. A run in which no step started asks for nothing: the next run would find the same
    lack of time."""
    left = any((u.exit_reason or "").startswith("not started: soft deadline") for u in result.units)
    in_ci = in_ci_job(app.environ)
    if result.code not in CI_ALLOWED or not (left or result.deferred):
        return result
    if _no_step_started(result):
        prefix = "continuation: not requested: " if cfg.ci.continuation == "dispatch" and in_ci else ""
        log.warning(
            "%sno step fitted before the soft deadline (%.0f s left at the first step); %s, or split the task",
            prefix,
            max(0.0, result.first_check_left_s or 0.0),
            raise_fix(found_budget.source if (found_budget := job_budget(cfg, app.environ)) else None),
        )
        return result
    if cfg.ci.continuation != "dispatch" or not in_ci:
        return result
    base = cfg.forge.base_branch
    try:
        answer = make_forge(cfg, app.environ, repo=app.repo).dispatch_continuation(base)
    except ForgeUnavailable:
        return result  # a local run without credentials: nothing to ask
    except Exception as exc:  # noqa: BLE001 - a warning, never a failure of the run
        log.warning("continuation: not requested (%s)", app.redactor.redact_text(str(exc)))
        return result
    log.info("continuation: %s (l4.yml on %s)", answer, base)
    return replace(result, continuation=answer)


def job_budget_s(cfg: L4Config, environ: Mapping[str, str]) -> int | None:
    """The CI job's budget in seconds, before the margin: `ci.time_budget`, or for `auto` GitLab's `CI_JOB_TIMEOUT` or
    GitHub's `L4_JOB_TIMEOUT_MINUTES` (the template's `timeout-minutes`, as a job env); None when it is unknown."""
    found = job_budget(cfg, environ)
    return found.seconds if found else None


def job_started_at(environ: Mapping[str, str]) -> datetime | None:
    """When the CI job started: `L4_JOB_STARTED_AT` (the GitHub templates' first step), else GitLab's
    `CI_JOB_STARTED_AT`; a value that does not parse is skipped. None when neither is usable (L4-IMP-066)."""
    for name in ("L4_JOB_STARTED_AT", "CI_JOB_STARTED_AT"):
        if not environ.get(name):
            continue
        with contextlib.suppress(ValueError):
            stamp = datetime.fromisoformat(environ[name])
            return stamp if stamp.tzinfo else stamp.replace(tzinfo=UTC)
    return None


def _gate_facts(environ: Mapping[str, str]) -> dict[str, object]:
    """`gate_env_ci` of `run.started` (L4-SEC-040): the sorted names of the CI variables the gates get, if any."""
    names = sorted(gate_ci_env(environ))
    return {"gate_env_ci": names} if names else {}


def _log_gate_env(environ: Mapping[str, str]) -> None:
    """Once per run (L4-SEC-040): a CI variable the gates do not get because its value is not a short word, by name
    only; and, when `CI=true` on a person's machine gives them the variables, one INFO line that says so."""
    for name in refused_ci_env(environ):
        log.warning(
            "the gates do not get %s: its value is not a short word (at most 16 letters, digits, '_', '-')", name
        )
    got = gate_ci_env(environ)
    if got and not in_ci_job(environ):
        shown = ", ".join(f"{name}={value}" for name, value in got.items())
        log.info(
            "the gates run with %s from this environment, not from a CI job: tools behave as in the repository's CI",
            shown,
        )


def _job_facts(cfg: L4Config, environ: Mapping[str, str]) -> dict[str, object]:
    """What `run.started` records of the job's budget (D1): `job_timeout_s` (before the margin) and `job_started_at`
    (ISO UTC), each only when known. Status reads them to tell a run that ended without a record."""
    facts: dict[str, object] = {}
    if (found := job_budget(cfg, environ)) is not None:
        facts["job_timeout_s"] = found.seconds
        facts["job_budget_source"] = found.source
    if (started := job_started_at(environ)) is not None:
        facts["job_started_at"] = started.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return facts


def job_remaining_s(cfg: L4Config, environ: Mapping[str, str], now: datetime, began: datetime | None) -> float | None:
    """Seconds of the CI job left before the soft deadline (L4-IMP-012): `ci.time_budget` minus
    `soft_deadline_margin`, minus what has passed since the job started; None when the budget is unknown (`auto`
    without GitLab's `CI_JOB_TIMEOUT` or GitHub's `L4_JOB_TIMEOUT_MINUTES`).
    The start is `L4_JOB_STARTED_AT`, else `CI_JOB_STARTED_AT`, else `began` (the run's start)."""
    total = job_budget_s(cfg, environ)
    if total is None:
        return None
    started = job_started_at(environ) or began or now
    return total - duration_seconds(cfg.ci.soft_deadline_margin) - (now - started).total_seconds()


def run_units(
    app: AppContext,
    cfg: L4Config,
    git: Git,
    chosen: Sequence[tuple[SpecProvider, UnitRef]],
    *,
    adapters: Mapping[str, AgentAdapter] | None,
    accepted: tuple[str, Mapping[str, tuple[Mapping[str, object], ...]]] | None = None,
    activated: tuple[str, Mapping[str, str]] | None = None,
    began: datetime | None = None,
) -> CommandResult:
    """The units one after the other. One that raises (HB-7, L4-CLI-001) ends with its own exit code and an
    `exit_reason`, and the units after it still run: its siblings must not lose their turn to it, and `outcome.json`
    lists every unit. The most severe code wins.

    L4-IMP-012, between units: once the soft deadline is known (`job_remaining_s`), no further unit starts when no time
    is left or the longest unit run so far (the estimate of the next) would not fit; the units left are listed with
    exit 10, untouched, for the next run. The first unit always starts.

    L4-IMP-066: when the budget is known the run deadline (`l4.deadline`) is armed for the length of the loop, counted
    from the job's start, so the steps of every unit can be checked and stopped (L4-IMP-067, L4-IMP-068)."""
    clock = services_module.SystemClock()  # looked up here so tests can control it
    waits = RunWaits()  # one wait budget for the whole run (L4-AVL-011)
    waits.began = began or clock.now()  # the run's start (`l4 run` took it before the plan step), even if a unit fails
    left = job_remaining_s(cfg, app.environ, clock.now(), waits.began)
    steps_started, first_left = 0, None
    if left is not None:
        if job_started_at(app.environ) is None:
            log.warning(
                "soft deadline: the job's start is unknown (no L4_JOB_STARTED_AT): counting from this run's start; "
                "l4 upgrade adds the step that records it"
            )
        deadline.arm(
            deadline.RunDeadline(at=clock.now() + timedelta(seconds=left), clock=clock, event=threading.Event())
        )
    try:
        result = _run_units(
            app, cfg, git, chosen, adapters=adapters, accepted=accepted, activated=activated, clock=clock, waits=waits
        )
    finally:
        if (armed := deadline.current()) is not None:
            steps_started = armed.started  # `continue_left_units` runs after this, when `current()` is None
            first_left = armed.first_deferred_left_s
        deadline.disarm()
    return replace(result, steps_started=steps_started, first_check_left_s=first_left)


def _run_units(
    app: AppContext,
    cfg: L4Config,
    git: Git,
    chosen: Sequence[tuple[SpecProvider, UnitRef]],
    *,
    adapters: Mapping[str, AgentAdapter] | None,
    accepted: tuple[str, Mapping[str, tuple[Mapping[str, object], ...]]] | None,
    activated: tuple[str, Mapping[str, str]] | None,
    clock: services_module.SystemClock,
    waits: RunWaits,
) -> CommandResult:
    codes: list[int] = []
    units: list[UnitOutcome] = []
    handed_back: list[str] = []  # the units a step of which was handed back at the soft deadline (L4-IMP-069)
    rejected: dict[str, str] = {}  # unit id -> why its run exited 14: a plan records it
    not_started: dict[str, tuple[int, str]] = {}  # unit id -> (exit, why) for a run that ended before it started
    setup_failed: dict[str, str] = {}  # unit id -> why its started run exited 3 (setup gate, sandbox): a plan stops
    busy: list[str] = []  # unit ids skipped because another run holds their lease
    idle: list[str] = []  # unit ids whose run did nothing: not charged to a plan, and chains no run (L4-YOLO-014)
    answered: list[str] = []  # unit ids whose delegate pass asks for the next run (L4-DLG-007)
    longest = 0.0  # the longest wall-clock time one unit took in this run: the estimate for the next
    for index, (provider, ref) in enumerate(chosen):
        if index:
            left = job_remaining_s(cfg, app.environ, clock.now(), waits.began)
            if handed_back or (left is not None and (left <= 0 or longest > left)):
                rest = chosen[index:]
                if handed_back:  # a hand-back stops the run's units: the next run starts them (D5)
                    why = f"unit {handed_back[-1]} was handed back at the soft deadline"
                else:
                    assert left is not None
                    why = f"{left:.0f} s left" + (f", next unit estimated {longest:.0f} s" if longest else "")
                log.info("soft deadline: %d unit(s) left for the next run (%s)", len(rest), why)
                for left_provider, left_ref in rest:
                    phase = _phase_of(cfg, git, left_provider, left_ref)
                    units.append(
                        UnitOutcome(
                            unit=left_ref.id,
                            phase_before=phase,
                            phase_after=phase,
                            exit_reason=f"not started: soft deadline ({why})",
                        )
                    )
                codes.append(ExitCode.CONTINUE)
                break
        began = clock.now()
        before = _phase_of(cfg, git, provider, ref)
        try:
            carrier = (accepted[0], tuple(accepted[1].get(ref.id, ()))) if accepted else None
            frozen = (activated[0], activated[1][ref.id]) if activated and ref.id in activated[1] else None
            done = run_unit_in_worktree(
                app, cfg, git, provider, ref, adapters=adapters, waits=waits, accepted=carrier, activated=frozen
            )
        except Exception as exc:  # noqa: BLE001 - classified: the exit code and a redacted one-line reason
            done = _failed_unit(app, cfg, git, provider, ref, exc, before)
        longest = max(longest, (clock.now() - began).total_seconds())
        codes.append(done.exit_code)
        units.append(done.outcome)
        if done.deferred:
            handed_back.append(ref.id)
        if done.busy:
            busy.append(ref.id)
        if done.idle:
            idle.append(ref.id)
        if done.delegate_answered:
            answered.append(ref.id)
        if ref.id not in waits.started and not done.busy:  # a usage error, a lease or worktree failure: it never began
            why = done.outcome.exit_reason or "the run ended before the unit started: see the run log"
            not_started[ref.id] = (int(done.exit_code), why)
        if done.exit_code == ExitCode.DOCTOR_FAILED and ref.id in waits.started:
            setup_failed[ref.id] = (
                done.outcome.exit_reason or "gates.setup failed or no sandbox is usable: see the run log"
            )
        if done.exit_code == ExitCode.REJECTED:
            rejected[ref.id] = done.outcome.exit_reason or "the unit's run rejected it (exit 14): see the run log"
    began = [ref.id for _, ref in chosen if ref.id in waits.started]
    return CommandResult(
        most_severe(codes), units, rejected=rejected, not_started=not_started, began=began, busy=busy,
        delegate_answered=answered, idle=idle, setup_failed=setup_failed, deferred=handed_back,
    )  # fmt: skip


def _phase_of(cfg: L4Config, git: Git, provider: SpecProvider, ref: UnitRef) -> str:
    """Where the unit stands, best effort: the reason a unit failed is the point, its phase only context."""
    try:
        return load_snapshot(provider, git, ref, branch_prefix=cfg.forge.branch_prefix).state.phase or "none"
    except Exception:  # noqa: BLE001
        log.debug("%s: the phase could not be read", ref.id, exc_info=True)
        return "none"


def _failed_unit(
    app: AppContext, cfg: L4Config, git: Git, provider: SpecProvider, ref: UnitRef, exc: Exception, before: str
) -> UnitRunResult:
    code, message = classify_exception(exc)
    redacted = app.redactor.redact_text(message)
    first = (redacted.splitlines() or [type(exc).__name__])[0]
    if isinstance(exc, GitError):  # git's own cause, not its command line (the same extraction as a fetch failure)
        first = fetch_cause(app, exc, limit=300)
    log.error("%s: %s", ref.id, first)
    log.debug("traceback", exc_info=exc)
    if isinstance(exc, PushFailed) and exc.refused:
        first = f"push refused by the forge: {first}"
    elif isinstance(exc, PushFailed) and exc.transient:
        first = f"push failed on the forge's side: {first}"
    after = _phase_of(cfg, git, provider, ref)  # whatever the failed run committed or pushed before it raised
    outcome = UnitOutcome(unit=ref.id, phase_before=before, phase_after=after, exit_reason=first[:300])
    return UnitRunResult(outcome, code)
