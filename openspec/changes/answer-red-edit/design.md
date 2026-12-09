## Context

Read at the base commit of this branch (the 0.4.62 release). Labels: [V] read in the code or in a replayed ledger, [I]
inferred and not run, [U] not verified.

- **Two recording rules exist today.** `Clarifier.reenter` (`src/l4/clarifier/clarifier.py:154`) records, for the unit's
  `questions.md`, `question.answered{id, by, answer_sha256, ...}` for every question that `is_answered`
  (`src/l4/specs/questions.py:731`) and whose digest the ledger does not hold, and `question.override` when a prompt of
  the unit already carried another text (`_consumed`, `:94`); the actor is `answer_actor` (`src/l4/clarifier/actor.py:113`).
  `fixloop._reenter` (`src/l4/verifier/fixloop.py:310`) records a fix unit's answers with `fix_unit` and the same
  `answer_actor`, but has no override branch [V]. `fix_hook` calls `_reenter` before each of its selections (`:527`), so a
  fix unit's loop already satisfies "record before selecting"; the parent's loop (`Orchestrator._implement`,
  `src/l4/orchestrator.py:1178`) does not [V].
- **The record never declines an answered question by who answered.** `reenter` records every `is_answered` question with
  its real actor (`by: human | agent | clarifier | delegate`); the rule "only a person decides this" is enforced at write
  time (L4-QMD-009, `l4 questions`) and by the readers of `by` (`unfrozen()`, `held`, the verdict ladder). The selection
  (`holds`, `questions.py:752`) calls the same `is_answered`, so what the selection frees and what the run records are
  one set once the record is made first [V].
- **The merge callback.** `race._merge` (`src/l4/vcs/race.py:62`) merges the remote head, calls `AnswerMerge.merged`
  (`Orchestrator._record_merged`, `orchestrator.py:442`, which appends `push.merged`), calls `rescan`, and the push follows.
  The merge leaves the run's ledger file dirty (`keep_dirty`); a line appended in the callback is not in the push that
  follows, it rides the next commit that holds the ledger (a red or green checkpoint, whose `task.red_ok` or `task.done`
  line is written before the commit) or the final ledger commit of `close()` (`orchestrator.py:1577`) [V; `push.merged`
  reached the archived ledgers of both consumer units the same way]. `Orchestrator.push` ends with `_sync_mirror()`
  (`:405`), and `ArchiveMirror._labels` (`src/l4/archive.py:398`) folds the ledger as it is on disk at each sync, so
  `l4:needs-answers` clears at the push that follows the merge [V]. After `ledger.finish` an append raises `LedgerClosed`
  (`src/l4/state/ledger.py:205`); the mirror already suppresses it, and `_record_merged` does not [V, read]. A merge in the
  final push of `close()` therefore raises from the callback, before `rescan` and the push: an existing hazard of
  `push.merged` [I: read, not run], which D1 ends for both appends.
- **Red's guard.** `_preexisting_changes` (`src/l4/implementer/tdd.py:1419`) compares each test that exists at the step's
  base with the work tree, per test on the AST (`tamper.compare`, `src/l4/implementer/tamper.py:482`): the test's own
  parts, and its closure, so a changed helper, fixture or constant that a test reads lists every test that reads it
  (`what it uses in this file changed: <name>`), and a statement that is not a plain definition lists every test of the
  file (L4-IMP-049). A deleted test that appears as the same definition elsewhere is a move and is not listed (`moved`).
  `_reject_preexisting` (`:1573`) fails the attempt with `guard.test_tamper`. Exemptions today: `[test-infra]`, stale
  tests (L4-OPS-015), tests the reviewed text names (`split_named`, L4-IMP-082, at most `MAX_NAMED_TESTS` = 5). Python
  only [V].
- **Green's red ids.** `run_green` passes `sorted(red.new_ids)` to `green_failures` (`tdd.py:2514`, again at `:2526`), and `_green_judged`
  (`:643`) fails only for an id of that list. The base report that `run_red` returns holds the earlier red tests as
  failing members, which `regressed` ignores (it lists base tests that passed). `resume_red` (`:2360`) rebuilds the base as
  the gate report at the checkpoint without the latest `task.red_ok.tests` [V].
- **The unfreeze rule.** `unfrozen()` (`unfreeze.py:232`) needs a `FreezeManifest`, which exists only after a red
  commit; run_red passes none, and `_unfreeze_parts` (`tdd.py:2864`) is called by green only [V]. Its eligibility part
  (human status, a recorded digest with `by: human | agent`, kind, `blocking_tasks`, the text names the file) is what R2
  needs without the manifest.
- **The ledger readers of `tests.superseded`.** `ladder._red_green` (`src/l4/verifier/ladder.py:350`) takes a record of
  any reason but `named_by_task` as "the test is gone" and removes its ids from the expected tests unless a later
  `task.red_ok` names them; `base_tests.split_allowed` (`:164`) lists any recorded id as `superseded by a changed
  criterion` unless the record is `named_by_task`; `integrity.check_tests` (`:320`) does the same for the summary;
  `integrity._later_red_changes` (`:418`) skips every recorded id, whatever the reason [V]. A new reason is read as `stale`
  in the first three until each reads it.
- **Existing evidence reader.** `earlier_red.confirmed_by_earlier_red` (`src/l4/implementer/earlier_red.py`) already
  takes an earlier red's `task.red_ok` of the same `fix_unit` context when its `base` and the `sha` of the
  `task.red_committed` with that task and base are ancestors of HEAD. The window of this change uses the same ancestry
  rule.

## Goals / Non-Goals

Goals: the consumer sequence finishes in one run, with no copy of a wrong test, no restored edit and no stale label; a
task that leaves a failing red test of its own behind cannot pass green; every other protection of an existing test stays.

Non-goals: see "Not in this change".

## Decisions

### D1. One recording rule, applied at two more points (L4-QMD-012)

`Orchestrator._record_answers(paths=None)` (new) applies the rule that `reenter` holds: `Clarifier.reenter(tasks=(),
refresh_index=False)` for the unit's file and, for a fix unit, the body of `fixloop._reenter` moved to a function of the
services (`record_fix_answers(services, fix) -> bool`) that `_reenter` and the orchestrator both call. Nothing is
copied: the second function exists today and the move only gives it a second caller.

- Call point (a): `_record_merged` appends `push.merged` as before and then calls `_record_answers`. `merged` is given
  the paths the merge changed (`moved.paths`); the unit's file is recorded when `<unit>/questions.md` is among them or
  when no path is known, and each fix unit whose `questions.md` is among them is recorded with its own function (with no path, as at (b), only the unit's own file is read: a fix unit's questions are recorded by the loop of the fix unit). The
  call writes only ledger lines (no commit, no index refresh, no mirror call: the push's own `_sync_mirror()` follows),
  so it cannot add a commit to a push that is in progress. The callback catches `LedgerClosed` around both appends, `push.merged` and the record, and writes
  neither; nothing else is caught, so a bug is not hidden. (Today `push.merged` is not guarded: SCN-QMD-38 needs both.)
  A `questions.md` that `QuestionsFile.load` cannot read raises `SpecError` (`specs/questions.py:460`, an `UnsafeFile`: a file over `MAX_QUESTIONS_BYTES`; a symlink never reaches the callback, because `_only_answers` (`vcs/race.py`) refuses to merge a path that is not a regular file, L4-RACE-001) [V]; inside a push callback that would fail the push, so the record step
  catches `SpecError` (in the callback and at the top of each iteration), records nothing and appends, once per run for that path and reason (the callback and the next selection meet the same file), `guard.violation{path, rule: "questions file", action: "ignored",
  reason}` (the existing event of the other ignored paths; no event exists for an unreadable questions file today [V,
  grep]). The selection that follows calls `self._questions()` and raises the same `SpecError` it raises today
  (SCN-QMD-39).
- Call point (b): `_implement` calls `_record_answers()` at the top of each iteration, before `self._questions()`
  reads the file the selection uses. When it recorded something it calls `answers_recorded()` (existing: a mirror sync
  once, when the open questions changed). A fix unit's loop is unchanged.
- The answered set is `is_answered`, the selection's own predicate. D1 adds no second predicate and no actor filter:
  a model's answer is recorded with its real actor and frees its task (decision 1 below).
- `reenter` also appends `question.override` and `question.unsubmitted_answer`. Mid-run they have the same meaning as at
  the start, and nothing reads `Reentry.overrides` but the event itself [V, no reader in `src/l4`], so no new action
  is needed. A consumed answer that was edited gets `question.override` and, as at the start, no grant.

Alternatives rejected: (1) recording only in the callback, which leaves the selection to read Status before any record
whenever the callback did not run (a closed ledger, a kill between the merge commit and the ledger line); (2) making the
selection read the ledger instead of Status, a second rule in the planner, the delegate pass and the dry run (`planner.py`,
`delegate/due.py` and `sim/dryrun.py` all read `holds` through `blocked_tasks` or `open_blocking_questions`); (3) refreshing the index row too: the labels and `l4 status`
fold the ledger, never the index [V], so it is cosmetic and stays out.

### D2. The grant of a red step: one eligibility function, the files that hold own tests (L4-IMP-123)

`unfrozen()` is split: `eligible_answers(questions, events, scope, *, delegate_unfreeze, fix_unit)` returns, per question that passes the checks before the file is looked at, an `Eligible(question, digest, answer, by, profile, model)`; `unfrozen()` calls it and keeps its
manifest part. `answer_edit.red_grant(wb, task, base_report)` (new) calls it with `delegate_unfreeze=False` and the `fix_unit` of the task's context, keeps the questions that
the ledger records `by: human | agent` (`by_whom`), and the files that the answer names (`names_path`) and that hold an
own test. The same actors open green and red; a delegate's accept and `answered-by-clarifier` open neither for red.
The ledger records are matched by the question's full key: `recorded_digests` and `delegate_records` read the id alone
today [V, `unfreeze.py:203`], and the events of a fix unit's questions are in the parent's ledger with a `fix_unit` field, so
a parent's Q-001 with the same text would grant a fix unit's Q-001. The function takes the task's `fix_unit` and compares
it with the event's (SCN-IMP-677); that changes green's reading too, as a bug fix.
`accepted` needs the question itself to name the file, as in green, so a clarifier suggestion cannot widen it. At most 3
files per question, as `MAX_PATHS_PER_QUESTION`.
`red_grant` computes `eligible_answers` first and returns an empty grant before any git work when nothing is eligible: `own_tests` (the window's ancestry checks, `unit_base_commit`, the AST of each test file) runs only for a run that has an eligible answer.

The own tests come from `own_red.own_tests(wb, task)` (new, Python only): the red ids of the window (D5) that are Python
tests of a file in `tdd.test_globs`, present in that file at HEAD and absent at `unit_base_commit(...)` (no base commit known: no own test, fail closed; a base file that does not parse, a test file over 2 MiB and a file that does not parse at HEAD give no own test either). A test is matched by its qualified name, `module[.Class]::function` without its
parameters (`named_tests.test_id` builds it from `(path, name)`), never by `tamper.names_test_id`, which compares the
function name and ignores the class (`tamper.py:521` [V]): an own `TestA.test_foo` and a base `TestB.test_foo` of one file
are two tests (SCN-IMP-674). There is no cap of this grant (decision 2 below): `MAX_NAMED_TESTS` keeps counting the tests of
`named_tests` only. Nothing of R2 reads a test of another language (decision 5): `answer_edit.red_grant` returns no grant
for a file that is not Python, and the prompt section and `task.red_unfrozen` list nothing for it.

### D3. The comparison is unchanged; the grant decides what it may list (L4-IMP-123)

`_preexisting_changes` keeps its job. A new `split_answered(found, grant)` beside `split_named` returns the listed tests
that are granted and `changed`, and the rest. The three places that read the comparison use `split_named` and then `split_answered`: `refuse_tampering` (`:1798`, before a hold on a pre-satisfied criterion), an early check before the verdict that refuses a named or granted test that red deleted, bound again or left unparsable (as for a named test, L4-IMP-082), and the late check after `classify_red` (`still_rejected`, `:2107`). A deleted, rebound or unparsable granted test is therefore refused before the verdict, and any test outside the grant after it, each with the reason it had: a step that only changes a protected test fails in `classify_red` first (`no new test`, or `red broke existing tests`), and `guard.test_tamper` is reached only when the verdict accepts the step. "A helper used only by the task's own tests" needs no code of its own: the
closure of `tamper.facts_of` lists every test that reads a changed helper, so the rule is "every listed test is
granted". A rename with an identical definition is a move and is not listed, for every test, today and after this
change (the brief says a rename stays refused; only a rename that changes the definition does).

### D4. A corrected test is a red test of the step (L4-IMP-123)

`classify_red` gets `answer_edited: Collection[str]` (the report ids of the granted, changed tests, found by their qualified name `module[.Class]::function` in the base report and in the step's own: `_answer_ids` with `own_red.qualified`, never `names_test_id`, which ignores the class). It treats them as new tests in the three places that read `new`: the "no new test" rule (`not new and not
named_proofs` at `tdd.py:602`), the passing check (`new tests passed before implementation`) and `_unfit` (the failure
kind). `named_tracing` is not reused: it refuses a test that did not pass at the base, and an own red test failed there
[V]. In `run_red` the ids join `new_ids` after `new_test_ids`, so the criteria check, the variant runs and `task.red_ok.tests`
read one set; `classify_red` also leaves `answer_edited` out of `regressed`, as it does `named_changed` (a corrected own test that
passed at the step's base, because another task's code made it pass, and fails now is a red test and not `red broke
existing tests`, SCN-IMP-675). `record_superseded` (`:1943`) emits, one record per question, `tests.superseded{reason: "answer", tests, vanished, base,
...}` before `task.red_ok`, as it does for the other reasons (`vanished`: the granted tests' ids in the base report that the
step's report no longer holds, for instance after a changed parametrisation), and `task.red_unfrozen` is emitted next to `named_tests.found`, before `step_or_replay`, once per question that names a file with an own test, also when every file it names stays closed (`kept` says why).
`stale_for` and `named_tests` are unaffected.

### D5. One window, read by R2, R3 and `resume_red` (L4-IMP-124)

`own_red.window(events, task, fix_unit, *, git)` (new, pure but for the ancestry check of `git`) returns the `task.red_ok` events of the task and context after the
newest `task.done` of that task and context and `tasks.reopened` that names it. A `unit.retried`, `unit.resumed` or
`unit.restarted` does not end it (decision 3 below).
`deadline.window` cannot be used: `task.red_committed` resets it. `own_red.red_ids(events, ...)` folds the ids in ledger
order as `ladder._red_green` does (a record of reason `stale` or `removed` removes the ids it lists, `answer` removes its
`vanished` ids and none of its `tests`, `named_by_task` removes none, a later `task.red_ok` adds again), and
`ladder._red_green` is changed to call the same function, so the verifier and green cannot disagree. The window is per
context: an event without `fix_unit` ends the window of the unit's own tasks, an event with one that of that fix unit's
task; no `tasks.reopened` carries a `fix_unit` today and `reopen.is_reopened` skips those that do [V]. A criterion edit on a
task that is not done ends no window; the stale-test handling of L4-OPS-015 records `tests.superseded{reason: "stale"}`,
which the fold subtracts. The ancestry check reads, per event, the `sha` of the
`task.red_committed` with the same task, context and `base`; when the run ended between the two events, the commit with
`L4-TDD: red` and the `L4-Task` whose first parent is `base`. An event whose commit is not an ancestor of HEAD is dropped
(a branch started again).

### D6. Green's required ids (L4-IMP-124)

`RedOutcome` gets `required: frozenset[str]` (every id green must pass), `earlier: Mapping[str, str]` (an id of an
earlier step to its red commit) and `dropped` (the earlier ids that the red commit's report lacks). `run_red` fills them after the commit, `resume_red` before it builds the base, by
`tdd.required_red` (the window and `own_red.red_sources`, the fold of `own_red.red_ids` that keeps each id's `task.red_ok`, and `own_red.red_sha` for its red commit) and the red commit's own report: the report of run (a) of the red step, or, for a resumed red, the report
of the checkpoint's run (`gate.report`), one tree for both paths. A report id that report does not hold is dropped, with
the reason `no longer exists`, only when a person's commit removed its test (`own_red.removed_by_person`): the test no
longer exists in its file at HEAD, and the first commit after the red commit at which it no longer exists is not the
harness's (`is_harness`, the author rule that the verifier's `_last_by_people` reads). The file comes from
`test_locate.file_of_id` over the files of the red commit (an id that it does not resolve, among them a dotted Python
module below the root of the repository, stays required); a Python test exists when `tamper.facts_of` finds a definition
of its qualified name, a test of another language when the title that the id carries occurs in the file, and a file that
is gone has no test, so a rename by a person is a removal by that commit. The walk is `git log --reverse --topo-order
--full-history <red commit>..HEAD -- <file>` (merges included), capped at 50 commits; beyond the cap, or when a blob
cannot be read or parsed, the id stays required. The trees and the per-revision test names are read once per call
(`own_red.Reads`). The first review attributed a removal to the newest commit that touched the file and was wrong in four
ways (a person's later edit took over a harness removal, a harness merge took over a person's removal, a person's merge of
the base after a harness removal, a skip that hides a test that still exists), so the question is who made the test
cease to exist. It reads the files of the red commit, so it holds for every language. `run_green` records each dropped id once, one record per id, as `tests.superseded{reason: "removed"}` (the ids of every `task.red_ok` are `must_contain` of step 3's test gate (`ladder.py:805-820`, `judge_test_gate`), so a dropped id that the verifier still expected would fail verification with `expected tests missing`). A harness step cannot release its own earlier test, by moving it into a file that is never collected or by removing it in a language whose guard does not read it: such an id stays required and green fails naming it. For a
targeted red (`red_check: targeted`) the step's report holds the old tests by their base status, so a test that the step
removed is seen on the next whole run [U]. `run_green` calls `green_failures(base, sorted(red.required), gate, red.superseded,
earlier=red.earlier)`; `_green_judged` appends the earlier step's ids and the blocked-question hint to its reason. The
recheck (`recheck_step`), `_undiscriminating`, `_hung_frozen` and the `_check_step` tuple of `loop.run_task` read
`required` where they read `new_ids` now; `_hung_frozen` also counts the test files that earlier red steps wrote (`manifest.preexisting`) as frozen, so a hung test of an earlier step is asked about like the step's own. When the failing earlier ids come from several red steps, the reason names every red commit (`red commits <a>, <b>`). In `resume_red` the earlier ids are removed from the rebuilt base too (they
are red tests, not members of the base). `task.earlier_red` is emitted by `run_green` once per attempt when `earlier` is
not empty or an id was dropped.

A pre-existing test file that the answer names and that the latest red did not touch is in `manifest.preexisting`
(`guards.build_manifest`), so an answer opens it for green as L4-IMP-015 says: the blocked-question path that R3
leads to has a working unfreeze for an earlier step's file.

### D7. What the verifier and the prompt read (L4-VER-032, L4-IMP-123)

- `ladder._red_green` (`ladder.py:350`, the source of `must_contain`): `removed` removes the ids it lists, `answer` removes its
  `vanished` ids and none of its `tests` (relying on the order of the step's own `tests.superseded` and `task.red_ok`
  would be fragile), `named_by_task` removes none.
- `integrity._answer_edits` (new, beside `_named_by_task`) maps id to question; `check_tests` adds `; changed in place, allowed by a person's answer (<question>): <ids>` to its summary for the tests that exempted a change (changed tests only: a deleted or bound-again test stays the blocker); `_later_red_changes` skips every recorded id today [V]; it
  takes an `answer` record's ids only for the red commit whose first parent is the record's `base` (`Commit.parent`, the
  first parent; `_answer_records` carries the `base`, and `_superseded` leaves the `answer` records out), and matches them by qualified name, because `names_test_id` ignores the class
  (`tamper.py:521` [V]); `check_tests` passes no commit, so an `answer` record exempts no test of the unit's base. `base_tests.split_allowed` lists `<id> (changed in place, a person's answer
  allowed it, <question>)`. These three are the only readers [V, grep over `src/l4`].
- The prompt: `prompt._answer_edit_section` (new, beside `_named_section`) with `PromptContext.answer_edits`; `red.md`
  names the exception in its rule "Leave every other existing test as it is" and `_PREEXISTING_ADVICE` names it, red
  template 15, `uv run python -m l4.templatelock --write`, and the pinned tests move (`test_prompt.py`,
  `test_prompt_output.py` and `test_prompt_context.py` pin the literal `red@14`; `test_prompt_cap.py` pins `{"red": 14}`,
  not that literal [V, grep]). SPEC L4-IMP-082 said 13 and the file says 14
  (L4-IMP-095 moved it): the SPEC text is fixed to the real history and states 15.

## Risks / Trade-offs

- **A removal by the harness is never released.** In short, a test that a harness step removed stays required (as does one it moved or deleted), and
  green fails naming it, whoever touches its file later: the id is dropped only when the first commit that lacks the test is
  a person's. The person's way out is to restore it in their own commit (then green must pass it) or to remove it again
  in a later commit of their own, which the rule then credits to them. The same holds for an id whose file the resolver
  cannot find (a dotted Python module below the root of the repository) or whose removal lies beyond the 50 commits of the
  walk: they fail closed.

- **R3 can fail a task that passes today.** A task whose earlier step left a failing red test of its own was done and
  failed later in verification; it now fails green, and when no code change can fix the test the agent must report
  `blocked`, a person must answer and green changes the file under L4-IMP-015. That is the intended path (a fix unit
  cannot change a test), and it costs a question. R3 alone, without R1 and R2, would have halted the consumer's case: the
  old tests are frozen and the answer unrecorded. The tasks are ordered R1, R2, R3 and ship in one release.
- **The window outlives a retry.** An earlier red test that is still wrong stays required after a person's retry or
  resume, as long as its red commit is in HEAD. A person who wants such a test gone removes it in a commit: the existence
  rule then drops the id.
- **No cap on the grant.** An answer that names a file lets red correct every own test in it. The set is bounded by what
  this task's own red steps recorded there, and a base test or another task's test in the file stays refused
  (SCN-IMP-671).
- **R2 is Python-only.** The guard that R2 relaxes reads Python. For another language red behaves as today and the prompt
  section is not shown; green under L4-IMP-015 and R3 are the way to correct the test.
- **A grant is a person's trust.** A corrected test is judged like a new one (it must fail by assertion; green must make it
  pass; the test-at-red check applies to green's own corrections), but a person's answer that names the wrong file
  lets red change that file's own-task tests. The grant is limited to tests this task's red steps wrote.
- **A removal between the red step and green.** A person's removal of an earlier red test after the latest red step and
  before green keeps its id required for that green (the red commit's report holds it), as it does for the latest step's ids
  today. Under a targeted red the step's report holds the old tests by their base status, so the drop cannot see a test the
  step itself removed. Neither adds a behaviour.
- **Eval.** The red template changes: `l4 eval --compare` (docs/eval.md) shows whether red got worse; the lock does not.
- **A record that no push carried** (a failed push) is not published (L4-RACE-002) and is written again at the next
  start; a grant made in the failed run stays on the runner.

## Decisions of the orchestrator on the points that the brief and the code left open

1. *A model's answer.* The recording rule is unchanged: it records every answered question with its real actor, and the
   selection frees its tasks (L4-QMD-005: `answered-by-clarifier` unblocks by design). There is no actor gate in `holds`.
   The R2 grant opens only for the actors that `unfrozen()` accepts (4 below).
2. *The cap.* An own test that an answer lets red correct is no named test: it does not count toward the cap of 5 of
   L4-IMP-082 and has no count cap of its own. The set is already bounded to the tests that this task's own red steps
   recorded in the files that the answers name (at most 3 files per question). A nine-test file is corrected with one answer.
3. *The window* ends only at the task's `task.done` and at `tasks.reopened` for the task. A retry, a resume and a restart do
   not end it, because the earlier red commits are still in HEAD, so their tests stay this task's red tests for R2 and for
   R3 (ending the window at a retry would bring the old gap back for that task). A restart that puts the unit on a new
   branch needs no event: the ancestry rule drops the ids whose red commit is no longer an ancestor of HEAD.
4. *Actors.* The grant follows `unfrozen()`: `by: human` or `by: agent` (an agent that the project allowed, L4-QMD-009),
   never the delegate or the clarifier.
5. *Languages.* R2 is Python-only end to end: the exemption, the counting as a red test and the prompt section. Only the
   Python guard and AST exist, and L4-IMP-089 would reject an edit-only step of another language. The remedy for another
   language is the other two requirements: with L4-QMD-012 the answer is recorded at once, so green may change the
   unfrozen file under L4-IMP-015, and R3 makes green pass the earlier red test (SCN-IMP-664). R3 applies to every language.

## Not in this change

- `resume_red` that resumes at green when other tasks' commits come after the red checkpoint (backlog 75c). The risk is
  that `restore_frozen` would put back later tasks' edits to shared support files. This change makes the other path
  correct instead.
- Refreshing the index row of `questions.md` outside `_LINT_PHASES` (cosmetic: the labels and `l4 status` fold the ledger).
- A fix unit editing its parent's or an earlier fix unit's red tests.
- The exemption and the counting of R2 for a language other than Python, and a corrected test that only a helper outside the
  test file changes.
- A gate on the actor of a recorded answer in the selection (decision 1).
- `config_opened` (L4-IMP-041) still matches ledger records by question id alone, not by fix unit, so the parent/fix-unit mix-up that `unfrozen()` no longer has remains there.
