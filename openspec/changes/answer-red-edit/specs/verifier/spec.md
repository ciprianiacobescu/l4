## MODIFIED Requirements

### Requirement: L4-VER-032 (amendment, a record of reason `answer`)
A test that a `tests.superseded{reason: "answer"}` event names SHALL be allowed and listed by the check of a later red
step's change of an earlier step's test, and SHALL stay among the tests the verifier expects from `task.red_ok`.

#### Scenario: SCN-VER-432 (+) A red step's in-place correction that a person's answer allowed is accepted and listed
- **Given** the unit of SCN-IMP-653 at verification: a red commit of task A that changed `test_a1..3`, which an earlier red commit of A wrote and the unit's base does not hold, and `tests.superseded{reason: "answer", question: Q-002}` that names them
- **When** step 1 compares the red commits and the base
- **Then** `a red step changed a test that an earlier step wrote` is not raised, the summary says `changed in place, allowed by a person's answer (Q-002): <ids>`, `split_allowed`, given one of the ids as a candidate, lists `<id> (changed in place, a person's answer allowed it, Q-002)` and not `superseded by a changed criterion` (step 1 runs the base's version of the test files, which do not hold these tests, so they are probably never its candidates [I]), and the three ids stay among the tests the verifier expects from the `task.red_ok` events

#### Scenario: SCN-VER-433 (−) A later red step that changed an earlier red test with no record is still a blocker
- **Given** the unit of SCN-VER-432 without the `tests.superseded` record
- **When** step 1 compares the red commits
- **Then** the blocker `a red step changed a test that an earlier step wrote` names each test, the task and the commit, as before
