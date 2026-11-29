## Purpose

A run records a person's answer before it acts on it. A person's answer lets red correct the task's own earlier red tests
in place, and green passes every red test of the task, not only the latest step's.

## ADDED Requirements

### Requirement: L4-QMD-012 A run records an answer before it acts on it
When a run treats a question of the unit, or of one of its fix units, as answered, the ledger SHALL already hold the record of that answer for the text the question has now. The rule that makes the record is the one of the run's start (`Clarifier.reenter` for the unit's `questions.md`, `fixloop._reenter` for a fix unit's); no other rule SHALL decide it. A question is recorded when it is answered (L4-QMD-005: Status `answered`, `accepted`, `answered-by-clarifier` or `dismissed`, with an answer text where one is needed; a `harness` question only when its answer is `accept` or `retry`) and the ledger holds no `question.answered` and no `question.override` of it with the digest of its text as it is now. The record is `question.answered{id, by, answer_sha256}` with the real actor of L4-QMD-009 (`by` is `human`, `agent`, `clarifier` or `delegate`, with `marker`, `profile`, `model` and `cli` where that requirement says so), or `question.override{id, previous_sha256, answer_sha256}` when a prompt of this unit already carried another text of the question (L4-QMD-006). The record of a fix unit's question carries `fix_unit` and folds as `<fix_unit>/Q-NNN`. A question that the rule does not call answered (a draft answer under Status `open`, a `harness` question with another answer, a section that the parse cannot read) is not recorded and frees no task; a draft is noted once as `question.unsubmitted_answer`, as at the run's start.

The run SHALL apply the rule at its start, as before, and also at these two points:
- (a) right after it merged answer commits that a person pushed to the unit branch during the run (L4-RACE-001): once for the unit's `questions.md`, and once for the `questions.md` of each fix unit that the merge changed, in the step that writes `push.merged`, before the push that follows; and
- (b) before each selection of the next task, in the loop of the unit and in the loop of a fix unit (the loop of a fix unit did this before).

The selection of the next task SHALL keep reading the Status of the file through the one predicate of L4-QMD-005 (`is_answered`), so the questions that the selection treats as answered are the questions that the rule records, and a task that an answered question held starts after the record of that answer. A record made at (a) or (b) is the record that the next run's start would make: the start finds it in the ledger and writes nothing for it. The rule SHALL NOT refresh the index table of `questions.md` and SHALL NOT make a commit. A `questions.md` that cannot be loaded (`SpecError`: a symlink, a file over the size limit, an unreadable file) records nothing at (a): the step appends `guard.violation{path, rule: "questions file", action: "ignored", reason}` (the event of the other ignored paths), raises nothing, and the push goes on; the selection then reads the file as it does today and raises the same error. A ledger that takes no more events (the final push of `close()`, after the run's end) is given no record (and no `push.merged`: the callback raises nothing), and the merge and the push go on; the next run's start records the answer. A record is a line of the run's ledger: it reaches the forge in the next commit that holds the ledger (a red or green checkpoint, L4-IMP-002) or in the run's final ledger commit, as `push.merged` does, and a run whose push of the unit branch failed publishes only what L4-RACE-002 keeps, so a record that no push carried is made again at the next start. The mirror that the push after a merge syncs reads the ledger, so the label `l4:needs-answers` and `l4 status` follow the record in the run that merged the answer. The grants of L4-IMP-015 and L4-IMP-123 read these records and no other.

#### Scenario: SCN-QMD-32 (+) An answer merged during the run is recorded before the task it held starts
- **Given** a unit with tasks A and B; task A's green was blocked on a technical question Q-002 (`Blocking tasks: A`) that names the test file `tests/test_widget.py`, and the run went on with task B; the ledger holds no `question.answered` of Q-002; a person pushes a commit that sets Q-002 to `answered` with a text that names `tests/test_widget.py`, while the run works on task B
- **When** the run's push after the green of task B is refused as moved, the harness merges that commit (`push.merged`), pushes, and the loop selects the next task
- **Then** the ledger holds `question.answered{id: Q-002, by: human, answer_sha256: <digest of the text>}` after `push.merged` and before the `task.started` of task A; the push of the merge goes on; the mirror that the push syncs sets no `l4:needs-answers` label, and `l4 status` of the unit lists no open question, in that run; a second application of the rule writes nothing, and the next run's start writes nothing for Q-002

#### Scenario: SCN-QMD-33 (+) A task that an answered question held is not started before the record
- **Given** a question Q-004 that holds task C and that is `answered` in the work tree, with no record of it in the ledger (the record of SCN-QMD-32 could not be written, or the file was changed in the work tree of a local run), and the loop of the unit about to select the next task
- **When** the loop selects
- **Then** `question.answered{id: Q-004}` is in the ledger before `task.started` of task C, with the actor of L4-QMD-009; and the loop of a fix unit, which applied the rule before each selection already, writes the same record for its own questions

#### Scenario: SCN-QMD-34 (+) A fix unit's answer merged during the run is recorded under the fix unit
- **Given** a unit in `fixing` with the open fix unit `A-fix-1`, whose `questions.md` has Q-001 open, holding the fix unit's task 1.1, and a unit's own Q-001 that is answered and recorded; a person's commit sets the fix unit's Q-001 to `answered` while the run pushes
- **When** the harness merges the commit (`push.merged{paths: [<unit folder>-fix-1/questions.md]}`)
- **Then** the ledger holds `question.answered{id: Q-001, fix_unit: A-fix-1, by: human, answer_sha256}`, which the fold keys as `A-fix-1/Q-001`; the record of the unit's own Q-001 is not touched

#### Scenario: SCN-QMD-35 (−) A question that the rule does not call answered is not recorded and frees no task
- **Given** after a merge: Q-005 with a text under Status `open` (a draft), Q-006 of kind `harness` answered `no thanks`, and Q-007 whose section the parse cannot read, each holding a pending task
- **When** the rule is applied
- **Then** nothing is recorded for Q-005 but one `question.unsubmitted_answer` (once for that text), nothing for Q-006 and Q-007, and the three tasks stay held: the selection starts none of them

#### Scenario: SCN-QMD-36 (+/−) A model's answer is recorded with its real actor and unfreezes nothing
- **Given** a question answered with Status `answered-by-clarifier`, one that the delegate accepted (`question.answered{by: delegate}` already in the ledger), and one that an agent answered through `l4 questions` (`By: ... (agent: <marker>)`), each merged during the run
- **When** the rule is applied
- **Then** each has its record with `by: clarifier`, `delegate` and `agent`, the tasks they hold start as L4-QMD-005 says, none of the three is a grant of L4-IMP-123 (the first two never, the third only under the actors of L4-IMP-015), and no record says `by: human`

#### Scenario: SCN-QMD-37 (−) An answer edited after a prompt carried it is an override, not a new answer
- **Given** Q-008 whose answer text a prompt of the unit already carried (`prompt.rendered{answers}` with its digest), and a person's commit that edits the text, merged during the run
- **When** the rule is applied
- **Then** the ledger holds `question.override{id: Q-008, previous_sha256, answer_sha256}` and no `question.answered` with the new digest, and no grant of L4-IMP-015 or L4-IMP-123 reads it

#### Scenario: SCN-QMD-38 (−) A ledger that takes no more events gets no record, and the push goes on
- **Given** the final push of `close()` after `run.finished`, and a person's answer commit that this push merges
- **When** the merge finishes
- **Then** no record and no `push.merged` is appended and no error is raised, the merge is pushed, and the next run's start writes `question.answered` for it; and when the run's push of the unit branch fails instead, the pending ledger holds no record that no push carried (L4-RACE-002), and the next run's start writes it

#### Scenario: SCN-QMD-39 (−) A questions.md that cannot be loaded records nothing and breaks no push
- **Given** a person's commit that the run merges and that leaves the unit's `questions.md` a symlink (or larger than the limit, or unreadable)
- **When** the merge finishes and the record step of L4-QMD-012 runs
- **Then** no `question.answered` is written, `guard.violation{path: "<unit folder>/questions.md", rule: "questions file", action: "ignored", reason}` is appended, the callback raises nothing and the push goes on; the selection that follows reads the file as it does today and raises the same `SpecError`, so the run does not start a task on an answer it could not read

### Requirement: L4-IMP-123 A person's answer lets red correct its own task's tests
A red step is a new step with the old test files in its base, so a red test that an earlier red step of the same task wrote is, for this step, an existing test, and L4-IMP-048 forbids changing it: the only compliant move was to append a corrected copy under a new name and leave the wrong test failing. When a person has answered that a test of the task is wrong, the red step SHALL change that test in place, under the rules below. Every other test stays protected as L4-IMP-048 says.

**The grant.** Before the agent of a red step runs, the harness SHALL compute the answers that grant red a correction (`implementer/answer_edit.py`, new). An answer grants when `unfrozen()` accepts it for a grant of reason `human_answer` (L4-IMP-015: Status `answered`, or `accepted` when the question itself names the file; the ledger holds `question.answered{by: human}` or `{by: agent}` with the digest of the text as it is now, L4-QMD-012; the kind is not `verdict` or `harness`; the question holds the task or one of its ancestors; at most 3 files per question). A delegate's accepted suggestion (L4-DLG-014), `answered-by-clarifier` and an answer that the ledger does not hold never grant. The eligibility part of `unfrozen()` SHALL be one function that green and red both call, so the two cannot disagree. It SHALL match a ledger record by the question's full key, the id and the `fix_unit` of the task's context (none for the unit's own tasks), and by the digest: a record of the parent unit's Q-001 does not grant a fix unit's Q-001 that has the same text, and a delegate's record is matched the same way. `recorded_digests` and `delegate_records` read the id alone today, so this corrects green too. Red has no freeze manifest: the files an answer can open for red are the files it names (`names_path`) that hold at least one **own test** of the task.

**Own tests.** The own tests of a task are the red ids of its window (L4-IMP-124) that are Python tests of a file that matches `tdd.test_globs`, that exist in that file at HEAD, and that do not exist at the unit's base commit (`unit_base_commit`; when no base commit is known, no test is an own test). A test is matched by its qualified name: the file, the class chain and the function, that is the id `module[.Class]::function` without its parameters, never by the function name alone (`tamper.names_test_id` ignores the class, so a `TestA.test_foo` and a `TestB.test_foo` of one file would be one test for it): the grant, the test of "absent at the unit's base commit" and the verifier's exemption use the qualified name. Tests of another task, of the base branch, of the parent unit (for a fix unit's task) and of an earlier fix unit are never own tests.

**The change (Python).** The grant is all the own tests of the files the answers name. It has no count cap of its own, and its tests do not count toward the cap of 5 of L4-IMP-082: the set is bounded by what the task's own red steps recorded in the files that the answers name, and an answer names at most 3 files. The comparison of L4-IMP-048 (`_preexisting_changes`, L4-IMP-045..049) is unchanged and decides which tests red changed: a test whose body, decorators or parametrisation changed, and every test whose closure changed (a helper, fixture or constant of the file that it reads, or a statement that is not a plain definition, which every test of the file reaches, L4-IMP-049). The attempt SHALL be accepted only when every test of that list (the list leaves out a test that only moved, L4-IMP-047) is a granted test (by qualified name) whose change is `changed`, not a deletion, a binding again or an unparsable file. Any other test of the list fails the attempt as L4-IMP-048 says, with the reason it has today. A helper is therefore changed in place when and only when every test that reads it is a granted test: a helper that a test of the base, of another task or outside the grant also reads keeps the attempt rejected with `what it uses in this file changed: <name>`.

**What a corrected test is.** A granted test that red changed counts as a test the step wrote, like a new test, for every rule of L4-IMP-002 checks 3 to 5: it MUST fail at red by assertion or with the stub's not-implemented error (a corrected test that passes is rejected as `new tests passed before implementation`), it meets the rule that a red step writes a test (a step that only corrects granted tests is not a `no new test` step), it traces criteria as a new test does, it is no regression (as a named test is, L4-IMP-082, it is left out of `red broke existing tests` even when it passed at the step's base, which another task's code can cause, and fails now: it is judged as a red test), and it is one of the red ids of the step: `task.red_ok.tests` lists it, so green MUST make it pass (L4-IMP-124). It does not need L4-IMP-093's proof that it passed at the base, which a test that failed there cannot give. A correction can change the ids a test reports (a changed parametrisation turns `test_x[old]` into `test_x[new]`): the old ids that the step's report no longer holds are the step's **vanished** ids.

**Records.** When a grant opens a file, or names one it keeps, the harness SHALL record `task.red_unfrozen{task, question, answer_sha256, by, paths, tests, kept: [{path, why}]}` before the agent runs. When the attempt is accepted, it SHALL record `tests.superseded{task, tests, criteria: [], reason: "answer", question, answer_sha256, base, vanished, language: "python"}` for the granted tests that red changed (`base` is the step's base commit, `vanished` the old ids), before `task.red_ok`, which lists the same ids. The verifier SHALL allow and list the tests of the record (L4-VER-032): `<id> (changed in place, a person's answer allowed it, <question>)`, and only for the red commit whose first parent is `base`: a later red step that changes the same tests again is judged by L4-VER-032 as today unless a new answer grants it. A test of the record stays among the tests the verifier expects, as a named test does (L4-IMP-082); its `vanished` ids are not expected, so that step 3's test gate (`must_contain`, `judge_test_gate`) does not fail with `expected tests missing` (`ladder._red_green`). The red prompt SHALL have a section `# Existing tests this answer lets you correct` that lists the own tests of the files the answers name with the question, and says to change each one in place and not to add a copy under a new name; the advice of a rejected attempt names the same exception. The red template's version SHALL be 15 (it is 14 in 0.4.62: L4-IMP-082 named 13 and L4-IMP-095 moved it to 14). The next green attempt reads the same answer under L4-IMP-015, so green may change the named file.

**Other languages.** R2 is Python-only end to end: the exemption, the counting as a red test and the prompt section. For a test file of another language no grant is computed, red behaves as it does today and the section is not shown, because only the Python guard and AST exist, and L4-IMP-089 would reject a step that only edits such a test (`no new test`). The remedy for such a task is the other two requirements: with L4-QMD-012 the answer is recorded at once, so green may change the unfrozen file under L4-IMP-015, and L4-IMP-124 makes green pass the earlier red test, or report `blocked` with a question that names the file.

#### Scenario: SCN-IMP-653 (+) A person's answer lets red correct its own earlier tests in place
- **Given** the state of SCN-QMD-32 after the record: task A's red step wrote the tests `test_a1`, `test_a2` and `test_a3` in `tests/test_widget.py` (`task.red_ok` with their three ids, its red commit an ancestor of HEAD, no `task.done` of A since), none of them at the unit's base commit; task B's green is the newest commit with an `L4-TDD` trailer, so `resume_red` finds no checkpoint of A; Q-002 is recorded `by: human` and its answer names `tests/test_widget.py`; the three tests assert a wrong value
- **When** task A starts again in the same run and its red step changes the three tests in place and adds no test
- **Then** `task.red_unfrozen{task: A, question: Q-002, paths: ["tests/test_widget.py"], tests: <the three ids>}` is recorded before the agent runs, and the prompt lists the three tests under `# Existing tests this answer lets you correct`; no `guard.test_tamper` is recorded; the three tests fail by assertion; `tests.superseded{reason: "answer", question: Q-002, tests: <the three ids>}` and then `task.red_ok{tests: <the three ids>}` are recorded; green has `task.unfrozen{paths: ["tests/test_widget.py"], reason: "human_answer", by: "human"}`, changes the file, and no `guard.test_tamper` of phase green follows; green passes the three tests, task A is done in the same run, and the label of SCN-QMD-32 is already gone

#### Scenario: SCN-IMP-654 (+) A helper that only the task's own tests read is corrected in place
- **Given** SCN-IMP-653 where `tests/test_widget.py` also holds the module-level helper `_rows` that exactly the three tests of task A read, and the wrong value is in `_rows`
- **When** red changes `_rows` only
- **Then** the comparison of L4-IMP-048 lists exactly the three tests (`what it uses in this file changed: _rows`), each is a granted test, the attempt is accepted, the three ids are in `task.red_ok.tests` and in `tests.superseded{reason: "answer"}`, and a test of another file is not listed

#### Scenario: SCN-IMP-655 (−) A test that exists at the unit's base commit stays protected
- **Given** SCN-IMP-653 where the answer also names `tests/test_legacy.py`, whose `test_old` exists at the unit's base commit and which no red step of task A wrote, and a file that holds both an own test and a base test
- **When** red changes `test_old`, or changes the own test and the base test of the shared file
- **Then** the attempt fails with `guard.test_tamper{phase: "red", rule: "pre-existing test", action: "rejected"}`, the reason `red changed tests that existed before this step: tests/test_legacy.py::test_old (its body, decorators or parametrisation changed)` (the same text as before this change), nothing is committed and no `tests.superseded` is recorded; in the shared file only the base test is named in the reason

#### Scenario: SCN-IMP-656 (−) A test of another task or of the parent unit stays protected
- **Given** SCN-IMP-653 where `tests/test_widget.py` also holds `test_c1`, written by the red step of task C (done), and, in a second case, a fix unit's task 1.1 whose answer names a file with the parent unit's tests of its own task 1.1
- **When** red changes `test_c1`, or the fix unit's red changes the parent's test
- **Then** each attempt fails as in SCN-IMP-655: a window and a grant are those of one task in one context (`fix_unit` absent or the same), whatever the task keys

#### Scenario: SCN-IMP-657 (−) A helper that a protected test also reads keeps the attempt rejected
- **Given** SCN-IMP-654 where a test of the unit's base commit in the same file also reads `_rows`, or a statement that is not a plain definition, which every test of the file reaches, is changed
- **When** red changes `_rows`
- **Then** the comparison lists the base test too (`what it uses in this file changed: _rows`), the attempt is rejected with the reason of L4-IMP-048, and nothing is recorded as superseded

#### Scenario: SCN-IMP-658 (−) A corrected test that passes at red fails the attempt like a passing new test
- **Given** SCN-IMP-653
- **When** red changes `test_a1` so that it passes against the current code
- **Then** the attempt fails with `new tests passed before implementation: <id of test_a1>`, nothing is committed, and no `tests.superseded` is recorded; a corrected test that fails with a `TypeError` fails as a new test does (`new tests`, the kind of its failure)

#### Scenario: SCN-IMP-659 (−) An answer that does not grant gives red nothing
- **Given** SCN-IMP-653 with one change per case: Q-002 is `answered` and the ledger holds no record of it, or one with another digest (the text was edited); Status `answered-by-clarifier`; a delegate's accepted suggestion; kind `verdict` or `harness`; a question that holds neither task A nor an ancestor; an answer that does not name `tests/test_widget.py`; `accepted` where the question itself does not name the file
- **When** red changes `test_a1` in place
- **Then** no `task.red_unfrozen` lists the file under `paths` (under `kept`, with the reason of L4-IMP-015, where that rule gives one), and the attempt fails as in SCN-IMP-655

#### Scenario: SCN-IMP-660 (−) A test outside the task's window is not an own test
- **Given** SCN-IMP-653 with one change per case: (1) a `task.done` of A after its `task.red_ok`; (2) a `tasks.reopened` that names A after it; (3) a red commit that is not an ancestor of HEAD (the unit was put on a new branch by `l4 restart`); (4) the tests were written in a fix unit's context and the new step is the parent's, or the other way
- **When** red changes the tests in place
- **Then** none of them is an own test, the attempt fails as in SCN-IMP-655, and for the reopened task the stale tests of L4-OPS-015 keep their own exemption

#### Scenario: SCN-IMP-661 (+/−) A deletion and a changed rename stay refused; nine own tests are corrected with one answer
- **Given** SCN-IMP-653 with nine own tests in `tests/test_widget.py`, which the answer names, and a task text that also names five existing tests of the base under L4-IMP-082
- **When** red deletes `test_a2`; or renames `test_a3` and changes its body; or changes the bodies of all nine in place
- **Then** the first two fail with `it was deleted` (a rename with another body is a deletion of the old name, as L4-IMP-047 says; a rename that keeps the definition is a move, as before); the third is accepted: all nine are granted, all nine are in `tests.superseded{reason: "answer"}` and in `task.red_ok.tests`, nothing is listed under `kept`, and the five tests named by the task text still count toward their own cap of 5 (L4-IMP-082)

#### Scenario: SCN-IMP-662 (+) A fix unit's red corrects its own earlier tests
- **Given** a fix unit `A-fix-1` whose task 1.1 wrote `test_f1` in `tests/test_fix.py` (`task.red_ok{fix_unit: "A-fix-1"}`), and the fix unit's Q-001 answered by a person, recorded under `A-fix-1/Q-001`, naming `tests/test_fix.py`; the parent unit's task 1.1 wrote `test_p1` in the same file
- **When** the fix unit's red step changes `test_f1` in place
- **Then** it is accepted; had it changed `test_p1`, it would be rejected as in SCN-IMP-656; the records carry `fix_unit: "A-fix-1"`

#### Scenario: SCN-IMP-663 (+) The prompt, the advice and the version say it
- **Given** the red prompt of SCN-IMP-653, and a red prompt of a task with no grant, and the red prompt of a task whose file is not Python
- **When** both are rendered, and a red attempt that changed a base test is rejected
- **Then** the first holds `# Existing tests this answer lets you correct`, the three tests and Q-002, and says to change them in place and add no copy; the others hold no such section; the advice of the rejection names the exception; both versions read `contract@13+red@15`, and the template lock holds `red` version 15

#### Scenario: SCN-IMP-664 (+) A test file of another language gets no grant; green and R3 are the remedy
- **Given** SCN-QMD-32 for a TypeScript test file that task A's earlier red step wrote (three tests, one of them wrong), and an answer that names the file
- **When** task A starts again in the same run
- **Then** no `task.red_unfrozen` is recorded, the prompt has no `# Existing tests this answer lets you correct`, no `tests.superseded{reason: "answer"}` is recorded, and red is judged by L4-IMP-089 as today (a step that only edits such a test is a `no new test` step); the answer was recorded at once (L4-QMD-012), so green may change the file under L4-IMP-015 (`task.unfrozen`), and green requires the three ids (L4-IMP-124): it corrects the wrong test and passes, or reports `blocked` with a question that names the file

#### Scenario: SCN-IMP-671 (−) A base test or another task's test in the same file stays refused beside nine own tests
- **Given** SCN-IMP-661 where `tests/test_widget.py` also holds `test_old`, a test of the unit's base commit, and `test_c1`, written by the red step of done task C
- **When** red corrects the nine own tests and also changes `test_old`, or changes `test_c1`
- **Then** the attempt fails as in SCN-IMP-655 and SCN-IMP-656, naming `test_old` or `test_c1` only, and nothing is recorded as superseded

#### Scenario: SCN-IMP-673 (+) A correction that changes a parametrisation: the old ids are not expected
- **Given** SCN-IMP-653 where `test_a1` reports `test_a1[old]` and the answer's correction changes its parametrisation, so that it reports `test_a1[new]` and no longer `test_a1[old]`
- **When** red accepts the step and the unit later reaches step 3
- **Then** `tests.superseded{reason: "answer", vanished: ["...test_a1[old]"]}` is recorded with `tests` holding `test_a1[new]` and the other corrected ids; `task.red_ok.tests` holds `test_a1[new]`; green requires `test_a1[new]` and not `test_a1[old]`; `ladder._red_green` expects `test_a1[new]` and not `test_a1[old]`, so step 3 does not fail with `expected tests missing`

#### Scenario: SCN-IMP-674 (−) A test of another class with the same function name is not an own test
- **Given** SCN-IMP-653 where `tests/test_widget.py` holds the own test `TestA.test_foo` (task A's red step) and the test `TestB.test_foo` of the unit's base commit
- **When** red changes `TestA.test_foo`, or `TestB.test_foo`, or both
- **Then** only `TestA.test_foo` may change: the first is accepted, the others fail as in SCN-IMP-655 naming `TestB.test_foo`, and `tests.superseded{reason: "answer"}` never names `TestB.test_foo`; the verifier's exemption of the record does not reach `TestB.test_foo` either

#### Scenario: SCN-IMP-675 (+) A corrected test that passed at the step's base is no regression
- **Given** SCN-IMP-653 where the own test `test_a3` passed at the step's base (code of another task made it pass) and the correction makes it assert what the answer says, so that it fails now by assertion
- **When** `classify_red` judges the step
- **Then** `test_a3` is not listed in `red broke existing tests`, it is judged as a red test of the step (it fails by assertion: accepted), and it is one of the ids of `task.red_ok`; a base test of the same file that passed and now fails is still `red broke existing tests`

#### Scenario: SCN-IMP-677 (−) A record of the parent's question does not grant a fix unit's question
- **Given** the parent unit's Q-001, answered by a person and recorded `question.answered{id: Q-001, by: human, answer_sha256: D}`, and the fix unit `A-fix-1` whose own Q-001 has the same text (digest D) and is answered but has no `question.answered{fix_unit: "A-fix-1"}`; both answers name `tests/test_fix.py`
- **When** the fix unit's red step, and its green, compute their grants
- **Then** neither grants anything from the parent's record: the fix unit's Q-001 has none until its own record `question.answered{id: Q-001, fix_unit: "A-fix-1"}` exists (L4-QMD-012); the same holds for a delegate's record

### Requirement: L4-IMP-124 Green makes every red test of the task pass
The check of L4-IMP-002 green (b), `red tests still failing`, SHALL use as red ids the ids of the latest red step of the task together with the ids of every earlier red step in the same **window**, less the ids of a `tests.superseded` record, folded in ledger order by the rule of the verifier's expected tests (`ladder._red_green`, which SHALL call the same function): a record of reason `stale` or `removed` removes the ids it lists from those of earlier `task.red_ok` events, a record of reason `answer` removes its `vanished` ids and none of its `tests`, a record of reason `named_by_task` removes none, and a later `task.red_ok` that names an id adds it again. `resume_red` SHALL rebuild the same set. The test-at-red run of a corrected test (L4-IMP-002, the check that names `the corrected test no longer discriminates`) SHALL read the same ids, so a test of an earlier red step that green corrects under an answer is judged too.

The **window** of a task is the run of its `task.red_ok` events (the same `task`, and the same `fix_unit`, absent for the unit's own tasks: task keys repeat in every fix unit) that comes after the newest of: a `task.done` of the task in that context, and a `tasks.reopened` that names the task (L4-OPS-015). An event without `fix_unit` ends the window of the unit's own tasks only; the window of a fix unit's task ends at the `task.done` that carries its `fix_unit` (no `tasks.reopened` carries a `fix_unit` today, and `reopen.is_reopened` skips every event with one). A spec edit that changes a criterion of a task that is not done does not end the window: it relies on the stale-test handling of L4-OPS-015, whose `tests.superseded{reason: "stale"}` the fold above subtracts. Nothing else ends it: a `unit.retried`, `unit.resumed` or `unit.restarted` does not, because the earlier red commits are still in HEAD, so their tests stay this task's red tests (a restart that puts the unit on a new branch is dropped by the ancestry rule below, not by the event). An event of the window counts only when its red commit is an ancestor of HEAD: the `sha` of the `task.red_committed` with the same task, context and `base`, or, when the run ended between `task.red_ok` and `task.red_committed`, the commit with `L4-TDD: red` for the task whose first parent is that `base`. The window is one rule, read by this requirement, by L4-IMP-123 and by `resume_red`.

An earlier id is not required when its test is not in the red commit's own report: the report of the latest red step's gate run (run (a)) or, for a resumed red, the report of the run at the red checkpoint, so both paths read one tree. A test that a person's commit removed, and a test that the latest red step itself moved (L4-IMP-047) or removed in a language whose guard does not read it, is not in that report and could never pass green. Such an id is listed in `task.earlier_red{task, attempt, tests, dropped: [{id, why}]}`, which green SHALL record when the required ids hold an id of an earlier step or when it dropped one (`tests` at most 50 ids), and green SHALL record each dropped id once as `tests.superseded{task, tests, criteria: [], reason: "removed"}`, so that the verifier does not expect it: the ids of every `task.red_ok` are the `must_contain` of step 3's test gate, which fails a missing one with `expected tests missing` (`ladder._red_green`). The reason of a failing check SHALL name the earlier step's tests: `red tests still failing: <ids>; written by an earlier red step of this task (red commit <10 hex>): <ids>`, and, when such an id fails, end with `; if no change of the code can make an earlier test pass, report status blocked with a question that names its file`. A task whose earlier red test fails and cannot be made to pass by the code therefore reaches the blocked-question path of L4-IMP-002 at green, where a person's answer unfreezes the file (L4-IMP-015), instead of passing green and failing later in verification, where a fix unit cannot change a test.

**Scope and risk.** This requirement reads report ids, so it holds for every language. A person's removal of an earlier red test after the latest red step and before green keeps its id required for that green, as the latest step's ids are today; under a targeted red (L4-IMP-118) the step's report holds the old tests by their base status, so the drop cannot see a test that the step itself removed. A task that passes green today with a stale failing red test of an earlier step now fails green; that is intended. It is only usable together with L4-QMD-012 and L4-IMP-123: without them the stale test is frozen and unanswered, and the task fails every green attempt until it halts.

#### Scenario: SCN-IMP-665 (+) Green fails while an earlier red test of the task fails
- **Given** task A with two `task.red_ok` events in its window: the first with `test_a1`, `test_a2` and `test_a3` (wrong, failing at the current code), the second with `test_a4`, `test_a5` and `test_a6` (appended copies); no answer; the agent's code makes the second three pass
- **When** green runs its gate
- **Then** green fails with `red tests still failing: <ids of test_a1..3>; written by an earlier red step of this task (red commit <10 hex>): <the same ids>; if no change of the code can make an earlier test pass, report status blocked with a question that names its file`, `task.earlier_red{tests: <the three ids>, dropped: []}` is recorded, and task A is not done (before this change green passed and verification failed later, where a fix unit cannot change a test)

#### Scenario: SCN-IMP-666 (+) An earlier red test that is gone from the red commit is not required
- **Given** SCN-IMP-665 where `test_a2` is not in the report of the latest red step's gate run (a person's commit removed it after the first red step, or the latest red step moved it)
- **When** green runs
- **Then** `test_a2` is not required, `task.earlier_red{dropped: [{id: <test_a2>, why: "no longer exists"}]}` names it, and green passes when the other five pass

#### Scenario: SCN-IMP-667 (+) A resumed red requires the same ids
- **Given** SCN-IMP-665 where the run ended after the second red commit, and the next run's `resume_red` finds that commit as the newest with `L4-TDD: red` for task A
- **When** green runs
- **Then** the required ids and the base report that `resume_red` rebuilt hold the six ids as red tests (none of them is a failing member of the base), and the result is that of SCN-IMP-665

#### Scenario: SCN-IMP-668 (−) A red step outside the window, or one that a record supersedes, is not required
- **Given** SCN-IMP-665 with one change per case: (1) a `task.done` of A between the two `task.red_ok` events; (2) a `tasks.reopened` that names A between them; (3) a first red commit that is not an ancestor of HEAD; (4) the first step in another `fix_unit`; (5) a `tests.superseded{reason: "stale"}` after the first step that names its ids; (6) a `tests.superseded{reason: "answer"}` after the first step that names them
- **When** green runs
- **Then** in cases (1) to (5) the first three ids are not required; in case (6) they are, because a record of that reason removes no id

#### Scenario: SCN-IMP-669 (+) A corrected test of an earlier step is judged against the red commit's code
- **Given** SCN-IMP-665 with an answer that names the file of the first step, so that green may change it, and a green step that edits `test_a1` to pass against the red commit's own code
- **When** green's test-at-red run judges the corrected tests
- **Then** the ids of the first step are among those it judges, and green fails with `the corrected test no longer discriminates: <id of test_a1> ...`

#### Scenario: SCN-IMP-670 (+) A retry, a resume or a restart does not end the window
- **Given** SCN-IMP-665 where a person ran `l4 retry` (then `l4 resume`) between the two `task.red_ok` events, the unit's branch kept both red commits, and the answer of SCN-IMP-653 names the file of the first step
- **When** red corrects the first step's tests in place, and, in another case, green runs without a correction
- **Then** the first step's tests are own tests and red may correct them; and green requires them, as in SCN-IMP-665; after an `l4 restart` that puts the unit on a new branch, the red commit is not an ancestor of HEAD and the ids are dropped by that rule (SCN-IMP-660 case 3)

#### Scenario: SCN-IMP-672 (+) A person removes an earlier red test: green passes and verification does not expect it
- **Given** SCN-IMP-665 where a person's commit removed `test_a2` (the first step's) after the first red step, and the latest red step's gate report does not hold it
- **When** green runs and the unit later reaches step 3 of verification
- **Then** green drops `test_a2` (`task.earlier_red{dropped: [{id: <test_a2>, why: "no longer exists"}]}`) and records `tests.superseded{reason: "removed", tests: [<test_a2>]}` once; green passes when the other five pass; `ladder._red_green` does not hold `test_a2`, so the test gate of step 3 has it in no `must_contain` and does not fail with `expected tests missing`

#### Scenario: SCN-IMP-676 (−) A window ends in its own context
- **Given** task 1.1 of the unit with a `task.red_ok` and task 1.1 of the fix unit `A-fix-1` with a `task.red_ok{fix_unit: "A-fix-1"}`; then a `task.done` of the unit's own 1.1 (no `fix_unit`), or in another case a `task.done{fix_unit: "A-fix-1"}` of the fix unit's 1.1; and a spec edit that changes a criterion of a task that is not done
- **When** green of the other task, or of the same task, runs
- **Then** the unit's `task.done` ends the window of the unit's own 1.1 only, and the fix unit's `task.done` that of the fix unit's 1.1 only; the criterion edit ends no window, and the stale tests of L4-OPS-015 (`tests.superseded{reason: "stale"}`) that it caused are not required
