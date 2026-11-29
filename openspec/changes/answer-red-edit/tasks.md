Read `design.md` first (D1-D7 and the decisions of the orchestrator). Requirements: L4-QMD-012, L4-IMP-123, L4-IMP-124, and the amendments of
L4-IMP-002, L4-IMP-015, L4-IMP-048, L4-IMP-082, L4-VER-032, L4-QMD-008, L4-QMD-009, L4-QMD-011, L4-RACE-001
(`docs/SPEC.md`); scenarios SCN-QMD-32..39, SCN-IMP-653..677, SCN-VER-432..434 (the deltas under `specs/`: `answer-red-edit/` holds the new
requirements, the other folders the amendments).
Order: group 1 (R1), then 2 (R2), then 3 (R3). R3 without R1 and R2 halts the consumer's case (the earlier red tests are
frozen and the answer is unrecorded), so group 3 is never released alone. Run single test files only
(`uv run --frozen pytest <file> -q -p no:cacheprovider`), never a directory, never two runs at once, and never a wait loop
on `pgrep`. Every group writes its tests first, runs them and sees them fail, then changes the code.

Test setup: R1 tests extend the bench of `tests/unit/orchestrator/test_answer_push_merge.py` (a real bare remote and two
clones) and `tests/unit/orchestrator/test_feedback_reentry.py`. R2 and R3 tests extend `tests/unit/implementer/test_tdd_red.py`
(`make_bench`, fake agent steps, scripted gate reports) and `test_red_preexisting_tests.py` (a bench with a real
`tamper.compare`); build ledgers with `LedgerEvent` as `test_named_unfreeze.py` does, and git repositories as
`tests/unit/verifier/test_integrity_superseded.py` does.

## 1. A run records an answer before it acts on it (L4-QMD-012, D1)

- [x] 1.1 Tests first, in a new `tests/unit/orchestrator/test_answer_recorded.py`: SCN-QMD-32 (a merge of an answer commit
  appends `question.answered` after `push.merged` and before the next `task.started`; the mirror sync of the push sets
  no `l4:needs-answers`; a second application writes nothing; the next start writes nothing), SCN-QMD-33 (the loop of
  the unit records before it selects), SCN-QMD-34 (a fix unit's answer is `question.answered{fix_unit}`, folded as
  `<fix>/Q-001`; the unit's own record is untouched), SCN-QMD-35 (a draft, a `harness` question with another answer and
  an unreadable section: no record, the task stays held, one `question.unsubmitted_answer`), SCN-QMD-36 (a
  `by: clarifier`, `delegate` and `agent` record; none is `human`), SCN-QMD-37 (`question.override`, no
  `question.answered`), SCN-QMD-38 (a closed ledger: no record, no `push.merged`, no exception, the push goes on; a failed push publishes
  no such line), SCN-QMD-39 (a `questions.md` that is a symlink or too large: `SpecError` is caught, no record, one
  `guard.violation{rule: "questions file"}`, the push goes on, the selection raises the same `SpecError` as today). Run it and see the tests fail.
- [x] 1.2 Then move the body of `fixloop._reenter` (`src/l4/verifier/fixloop.py`) to `record_fix_answers(services, fix)
  -> bool` and let `_reenter(ctx, fix)` call it; add `Orchestrator._record_answers(paths=None)` (`src/l4/orchestrator.py`):
  `Clarifier.reenter(tasks=(), refresh_index=False)` for the unit's file, `record_fix_answers` for each fix unit
  (`family_of(self._ctx).units()[1:]`) whose `questions.md` is among `paths`; `_record_merged` catches `LedgerClosed` around both its `push.merged` append and the record, and `_record_answers` catches
  `SpecError` from `QuestionsFile.load` and appends the `guard.violation` (D1); nothing else is caught.
  Call it from `_record_merged` after `push.merged` (give `AnswerMerge.merged` the paths it already gets) and at the top of
  each iteration of `_implement`, before `self._questions()`, followed by `answers_recorded()` when it recorded
  something. Run `test_answer_recorded.py`, then `test_answer_push_merge.py`, `test_feedback_reentry.py`,
  `tests/unit/clarifier/test_clarifier_run.py` and `tests/unit/verifier/test_fixloop.py`, one at a time: nothing of
  them changes.
- [x] 1.3 Read `Orchestrator.close()` and `_publish_failed_tail` and say, in a test of 1.1 (SCN-QMD-38), that a record
  that no push carried is not in the lock ref's pending ledger (`state.pending.failed_push_tail` keeps only the lines the
  branch has, `budget.cost`, `lock.released` and `run.finished`). If it keeps the new line, change the filter and
  record it in `design.md`.

## 2. A person's answer lets red correct its own earlier tests (L4-IMP-123, D2-D4, D7)

- [ ] 2.1 Tests first, in a new `tests/unit/implementer/test_own_red.py` (pure functions over a list of `LedgerEvent` and a
  git repository): `window` (SCN-IMP-660 and SCN-IMP-670: ends at `task.done` and `tasks.reopened` only, a `unit.retried`, `unit.resumed` and
  `unit.restarted` do not end it; a red
  commit that is not an ancestor; another `fix_unit`; a `task.red_ok` with no `task.red_committed`, found by the trailer
  and the first parent), `red_ids` (a record of reason `stale` removes, `named_by_task` and `answer` do not, a later
  `task.red_ok` adds again: SCN-IMP-668 cases 5 and 6; a `removed` record removes its ids, an `answer` record removes its `vanished` ids and none of
  its `tests`), `own_tests` (Python tests matched by qualified name `module[.Class]::function`, never by function name alone: SCN-IMP-674;
  present at HEAD and absent at the unit's base; no base commit known: none; a test of another language: none), the
  per-context window (SCN-IMP-676: an event without `fix_unit` ends the unit's own windows only; a criterion edit on a task
  that is not done ends none). Run it and see the tests fail.
- [ ] 2.2 Then add `src/l4/implementer/own_red.py` (`window`, `red_ids`, `own_tests`; the ancestry rule of
  `earlier_red.py`, reused not copied) and make `ladder._red_green` (`src/l4/verifier/ladder.py`) call `red_ids` with
  the reasons of D5. Run `test_own_red.py`, then `tests/unit/verifier/test_red_green_superseded.py`.
- [ ] 2.3 Tests first, in a new `tests/unit/implementer/test_red_answer_grant.py`: `eligible_answers` and `unfrozen()` give
  the same grants as before (the table of `test_unfreeze.py` runs against both), and `red_grant` (SCN-IMP-653, 659, 677: a
  recorded `by: human` answer that names the file grants; no record, an edited text, `answered-by-clarifier`, a
  delegate's accept, `verdict` or `harness`, a question that does not hold the task, a file the answer does not name, an
  `accepted` that the question does not name: no grant; `by: agent` grants; a record of the parent's Q-001 with the same digest does not grant a fix unit's Q-001, and a delegate's
  record neither: SCN-IMP-677; more than 3 files; no count cap, and the
  tests of `named_tests` keep their cap of 5: SCN-IMP-661). Run it and see the tests fail.
- [ ] 2.4 Then split the eligibility part of `unfrozen()` (`src/l4/implementer/unfreeze.py`) into `eligible_answers`, keep
  `unfrozen()`'s output as before for a unit's own tasks (records matched by id, `fix_unit` and digest; a fix unit's task no
  longer reads the parent's record), and add `src/l4/implementer/answer_edit.py` (`red_grant(wb, task, base_report)
  -> AnswerEdit`, with the granted `(path, name)` pairs, the files, the question, the digest, the actor and `kept`).
  Run both files, then `test_unfreeze.py`, `test_unfreeze_delegate.py`, `test_unfreeze_note.py` and `test_named_unfreeze.py`.
- [ ] 2.5 Tests first, in a new `tests/unit/implementer/test_red_answer_edit.py` (the bench of `test_red_preexisting_tests.py`):
  SCN-IMP-653 (three own tests corrected in place: accepted, `task.red_unfrozen` before the agent, `tests.superseded`
  then `task.red_ok` with the three ids, no `guard.test_tamper`), SCN-IMP-654 (a helper only they read), SCN-IMP-655,
  656, 657 (rejected with today's reason, nothing recorded; a helper a base test also reads; a statement every test
  reaches), SCN-IMP-658 (a corrected test that passes: `new tests passed before implementation`; a `TypeError`), SCN-IMP-659,
  SCN-IMP-661 (a deletion, a rename with another body, nine tests corrected with one answer), SCN-IMP-671 (a base test and
  another task's test beside them stay refused), SCN-IMP-662 (a fix unit's context), SCN-IMP-664
  (a TypeScript file: no grant, no section, red as today), SCN-IMP-673 (a changed parametrisation: `vanished` and the new ids
  in `task.red_ok`), SCN-IMP-674 (`TestA.test_foo` own, `TestB.test_foo` of the base: only the first may change), SCN-IMP-675
  (a corrected test that passed at the base is no `red broke existing tests`), and a step that only corrects granted tests is not a `no new test` step. Run it and see
  the tests fail.
- [ ] 2.6 Then in `src/l4/implementer/tdd.py`: `split_answered(found, grant)` beside `split_named` (the listed tests that are
  granted and `changed`, and the rest); use it in `refuse_tampering` and in the late `still_rejected` check of
  `run_red`; `classify_red(..., answer_edited=)` (D4: counted as new, left out of `regressed` like `named_changed`); in `run_red`
  compute the grant before `step_or_replay`, emit `task.red_unfrozen`, add the ids to `new_ids`, and emit
  `tests.superseded{reason: "answer", base, vanished}` in `record_superseded`;
  `_PREEXISTING_ADVICE` names the exception. Run `test_red_answer_edit.py`, then `test_tdd_red.py`,
  `test_red_preexisting_tests.py`, `test_named_tests.py`, `test_named_tests_trace.py` and `test_tdd_red_targeted.py`.
- [ ] 2.7 Tests first, in `tests/unit/implementer/test_prompt.py` and a new `tests/unit/implementer/test_prompt_red_answer.py`
  (SCN-IMP-663 and SCN-IMP-664: the section for Python tests, its data block of one bounded line per test, the question, no section without a grant or for a file of another language; the
  versions read `contract@13+red@15`), then add `_answer_edit_section` and `PromptContext.answer_edits`
  (`src/l4/implementer/prompt.py`, passed by `tdd._prompt`), the rule text of `templates/red.md` (version 15), run
  `uv run python -m l4.templatelock --write`, and change the pinned literal `red@14` to `red@15` in `test_prompt.py`,
  `test_prompt_output.py` and `test_prompt_context.py`, and the pinned `{"red": 14}` of `test_prompt_cap.py` to 15 (grep: that
  file does not hold the literal `red@14`). Run each, then `tests/unit/test_template_lock.py`.

## 3. Green makes every red test of the task pass (L4-IMP-124, D5, D6)

- [ ] 3.1 Tests first, in a new `tests/unit/implementer/test_green_earlier_red.py`: SCN-IMP-665 (an earlier step's failing
  test fails green with the reason text and the hint; `task.earlier_red`), SCN-IMP-666 (an id that the red commit's own report lacks is
  dropped and named: a person's removal and the red step's own move), SCN-IMP-672 and SCN-IMP-673 (a `removed` record, and the
  old ids of a changed parametrisation, are not in `ladder._red_green`, so `must_contain` of step 3's gate and
  `judge_test_gate` do not fail with `expected tests missing`), SCN-IMP-676 (the window per context), SCN-IMP-667 (`resume_red` rebuilds `required` from the checkpoint's report, and the rebuilt base does not hold the
  earlier ids as failing), SCN-IMP-668, SCN-IMP-669 (`_undiscriminating` reads the union), SCN-IMP-670 (a retry, a resume and a restart do not end the window), a task with one red step is judged as
  before (`green_failures` with no `earlier` gives today's text), and `loop._hung_frozen` for an earlier step's test.
  Run it and see the tests fail.
- [ ] 3.2 Then `RedOutcome.required` and `RedOutcome.earlier` (`src/l4/implementer/tdd.py`), filled by `run_red` after the
  commit and by `resume_red` before it builds the base; `green_failures(..., earlier=)` and `_green_judged`; `run_green`
  passes `red.required`, emits `task.earlier_red` and, once per dropped id, `tests.superseded{reason: "removed"}`, and its recheck, `_undiscriminating` and the `_check_step` tuple of
  `loop.run_task` read `required`; `loop._hung_frozen` too. Run `test_green_earlier_red.py`, then `test_tdd_green.py`,
  `test_tdd_green_red_check.py`, `test_replay_green_freeze.py`, `test_attempt_renewal.py` and `test_unfreeze.py`.

## 4. What the verifier reads (L4-VER-032, D7)

- [ ] 4.1 Tests first, in a new `tests/unit/verifier/test_answer_superseded.py` (the bench of `test_integrity_superseded.py`):
  SCN-VER-432 (`_later_red_changes` is empty with the record; the summary of `check_tests` carries the new text, not
  `superseded by a changed criterion`; `ladder._red_green` keeps the ids expected; `base_tests.split_allowed` is called
  directly with one of the ids as a candidate, because step 1 runs the base's version of the files and probably never
  meets these tests [I]; read the caller first and say in the test if it can), SCN-VER-433 (no record: the blocker as before), SCN-VER-434 (the record exempts only the red commit whose first parent is its
  `base`; a second red commit that changes the same tests is the blocker; a `TestB.test_foo` of the base is never exempted
  by a record of `TestA.test_foo`).
- [ ] 4.2 Then `integrity._answer_edits` and the summary of `check_tests` (`src/l4/verifier/integrity.py`), `_superseded` and
  `_later_red_changes` (an `answer` record's ids only for the commit whose `Commit.parent` is its `base`, matched by
  qualified name), `base_tests.split_allowed` (`src/l4/verifier/base_tests.py`), and `ladder._red_green` (`removed`, and the
  `vanished` ids of `answer`; the same fold as `own_red.red_ids`). Run
  `test_answer_superseded.py`, then `test_integrity_superseded.py`, `test_red_green_superseded.py`, `test_base_tests.py` and
  `test_base_tests_named_support.py`.

## 5. Docs

- [ ] 5.1 Tests first, in a new `tests/unit/docs/test_answer_red_edit_docs.py` (the shape of `test_red_check_targeted_docs.py`):
  `docs/SPEC.md` holds L4-QMD-012, L4-IMP-123, L4-IMP-124, the scenarios SCN-QMD-32..39, SCN-IMP-653..677 and
  SCN-VER-432..434, change-table row 147, `red@15` in the three template scenarios, and no `red template's version SHALL
  be 13`; `CHANGELOG.md` has an `## Unreleased` section above the newest release with the entries below.
- [ ] 5.2 Then check the text against the code that groups 1 to 4 left: the event fields of the ledger records paragraph,
  the names in row 147 and the window events. `docs/runbook.md`: add to the paragraph on answering questions that a
  person's answer to a wrong red test of the task is applied in place in the same run, and that a task whose earlier red
  test still fails ends green with a reason that names it. Run `uv run --frozen python scripts/check_spec.py
  docs/SPEC.md`, `openspec validate answer-red-edit --strict`, `uv run --frozen ruff check .`, and the docs test.
