## Why

Two consumer ledgers (read-only, replayed; the units are merged and archived) show one failing sequence. [V] below means
read in the ledger or in the code; [I] means inferred.

1. A task (A) blocks at green on a question that names its own red test file, and the run goes on with another task (B).
2. A person's answer commit arrives while the run works on B, and the run merges it (L4-RACE-001). Only `push.merged` is
   written. No `question.answered` is: that event is written only by `Clarifier.reenter` at the start of the next run
   [V, `src/l4/orchestrator.py:442-443`, `:500`, `src/l4/clarifier/clarifier.py:154`].
3. The task selection reads the Status in `questions.md` (`holds`, `src/l4/specs/questions.py:752`), so A starts again in
   the same run [V, both ledgers].
4. `resume_red` finds no checkpoint, because the newest `L4-TDD` commit is B's green (`_last_checkpoint`,
   `src/l4/implementer/tdd.py:2237`), so red runs again with A's own red tests in its base. Red may not change a test
   that exists at its base (L4-IMP-048; `_preexisting_changes`, `:1419`), A's own tests included, so the only compliant
   move was to append corrected copies under new names and leave the wrong tests failing [V: two attempts rejected with
   `guard.test_tamper`, then an accepted red that appended].
5. Green's edit of the old test was put back (`guard.test_tamper`, phase green), because the unfreeze grant needs a
   recorded `question.answered` with the answer's digest (`unfrozen()`, `src/l4/implementer/unfreeze.py:232`) [V].
6. Green counted the task done: it judges only the ids of the latest red step (`green_failures`, `_green_judged`,
   `tdd.py:631-671`), and the old wrong tests are failing members of the base report, which it ignores [V]. Verification
   then failed on them, and a fix unit cannot change a test.
7. The label `l4:needs-answers` and `l4 status` come from the ledger's fold, so both stayed stale for about two hours
   until the next run's start recorded the answer [V].

The replay also showed what red had to change: in the first ledger a helper that three tests read (the guard said `what it
uses in this file changed`), in the second the bodies of nine tests in one file [V]. The first is the case of
SCN-IMP-654; the second is SCN-IMP-661 (nine tests, one answer, no cap).

## What Changes

- **R1, L4-QMD-012.** A run records an answer before it acts on it: the rule of the run's start (`question.answered` with
  the real actor, `question.override` for an edited consumed answer, `fix_unit` for a fix unit) is applied right after a
  merge of answer commits and before each task selection. No second rule is added. The grant, the task restart, the
  label and `l4 status` then read one state in the run.
- **R2, L4-IMP-123, amends L4-IMP-048, L4-IMP-082, L4-IMP-015, L4-VER-032.** When a person's answer (the grants of
  L4-IMP-015) names a test file, red changes in place, in that file, the tests that earlier red steps of the same task
  wrote and that the unit's base does not hold, and the helpers only those tests read (no count cap). Everything else stays protected. A
  corrected test must fail by assertion, counts as a test of the step, joins `task.red_ok.tests`, and is recorded as
  `tests.superseded{reason: "answer"}`, which the verifier allows and lists. The red prompt says so, and the red
  template goes from 14 to 15 (L4-IMP-082 still says 13; the file says 14).
  R2 is Python-only end to end (the exemption, the counting and the prompt section: only the Python guard and AST exist);
  for another language the answer unfreezes the file for green and R3 makes green pass the test.
- **R3, L4-IMP-124, amends L4-IMP-002 green (b).** Green requires every red test of the task's window (it ends at the task's `task.done` and at `tasks.reopened`; the ids of its
  earlier red steps too, less the superseded ones, and less a test that no longer exists, which is recorded as `tests.superseded{reason: "removed"}`
  so that verification does not expect it), and names the earlier step's
  tests in its reason. `resume_red` rebuilds the same set, and the test-at-red check of corrected tests reads it.

R3 without R1 and R2 halts the consumer's case: green would require tests that it cannot change and nobody could unfreeze.
The three ship together.

## Not in this change

See `design.md`, "Not in this change": `resume_red` across other tasks' commits, the questions.md index row outside the
lint phases, a fix unit editing its parent's red tests, R2 for other languages.

## Capabilities

### New Capabilities

- `answer-red-edit`: L4-QMD-012 (a run records an answer before it acts on it), L4-IMP-123 (a person's answer lets red
  correct its own task's tests), L4-IMP-124 (green makes every red test of the task pass).

### Modified Capabilities

The deltas of the amendments sit in the folders of the capabilities that own the requirements (`implementer`: L4-IMP-002 and
L4-IMP-048; `named-tests`: L4-IMP-082; `freeze-named-paths`: L4-IMP-015; `verifier`: L4-VER-032; `question-actors`: L4-QMD-009;
`operator-questions`: L4-QMD-008; `answer-push-merge`: L4-QMD-011; `unit-locks`: L4-RACE-001), found by `grep` over
`openspec/changes/*/specs` because `openspec/specs/` is empty. Amended in place in `docs/SPEC.md`, each with a pointer to
the new requirements:

- L4-IMP-002 (the red and green paragraphs), L4-IMP-015 (red reads the same answers), L4-IMP-048 (a third exemption),
  L4-IMP-082 (the template version that SPEC states), L4-VER-032 (a record of reason
  `answer` is allowed, listed and expected).
- L4-QMD-008, L4-QMD-009, L4-QMD-011 and L4-RACE-001: where the text says that "the next run records" an answer.
- The ledger records paragraph of 12.1 and change-table row 147; `CHANGELOG.md`.

## Impact

- `src/l4/orchestrator.py` (`_record_merged`, `_implement`, a new `_record_answers`), `src/l4/verifier/fixloop.py`
  (`_reenter` moves its body to a function of the services), `src/l4/implementer/unfreeze.py` (the eligibility part of
  `unfrozen()` as one function), new `src/l4/implementer/own_red.py` and `src/l4/implementer/answer_edit.py`,
  `src/l4/implementer/tdd.py` (`run_red`, `classify_red`, `resume_red`, `run_green`, `green_failures`,
  `_undiscriminating`, `RedOutcome`), `src/l4/implementer/loop.py` (`_hung_frozen`), `src/l4/implementer/prompt.py`
  and `templates/red.md`, `src/l4/templates.lock.json`, `src/l4/verifier/integrity.py`, `base_tests.py`, `ladder.py`.
- `docs/SPEC.md`, `CHANGELOG.md`. No configuration key, no schema change, no change to the skill.
- Ledger: new events `task.red_unfrozen`, `task.earlier_red`; new reasons `answer` and `removed` on `tests.superseded`; more
  `question.answered` and `question.override` lines in a run that merged answers. An older harness ignores the two events
  and reads the reason as a stale test (the verifier then lists "superseded by a changed criterion").
- Behaviour: a unit that waits on a person's answer to a wrong red test of its own now gets the correction in the same
  run, and a task with a stale failing red test of an earlier step no longer passes green.
