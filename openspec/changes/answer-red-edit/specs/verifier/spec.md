## MODIFIED Requirements

### Requirement: L4-VER-032 (amendment, a record of reason `answer`)
A test that a `tests.superseded{reason: "answer"}` event names, matched by its qualified name, SHALL be allowed and listed
by the check of a later red step's change of an earlier step's test for the red commit whose first parent is the record's
`base` only (changed tests only: a deleted test stays the blocker), and SHALL stay among the tests the verifier expects from `task.red_ok`; the record's `vanished` ids and the ids of
a record of reason `removed` SHALL NOT be expected (`ladder._red_green`). A record of reason `removed` SHALL exempt a change only for the test whose qualified name (`module[.Class]::function`) it lists, never by the function name alone (`names_test_id` is class-insensitive).

#### Scenario: SCN-VER-432 (+) A red step's in-place correction that a person's answer allowed is accepted and listed
- **Given** the unit of SCN-IMP-653 at verification: a red commit of task A that changed `test_a1..3`, which an earlier red commit of A wrote and the unit's base does not hold, and `tests.superseded{reason: "answer", question: Q-002}` that names them
- **When** step 1 compares the red commits and the base
- **Then** `a red step changed a test that an earlier step wrote` is not raised, the summary says `changed in place, allowed by a person's answer (Q-002): <ids>`, `split_allowed`, given one of the ids as a candidate, lists `<id> (changed in place, a person's answer allowed it, Q-002)` and not `superseded by a changed criterion` (step 1 runs the base's version of the test files, which do not hold these tests, so they are probably never its candidates [I]), and the three ids stay among the tests the verifier expects from the `task.red_ok` events

#### Scenario: SCN-VER-433 (−) A later red step that changed an earlier red test with no record is still a blocker
- **Given** the unit of SCN-VER-432 without the `tests.superseded` record
- **When** step 1 compares the red commits
- **Then** the blocker `a red step changed a test that an earlier step wrote` names each test, the task and the commit, as before

#### Scenario: SCN-VER-434 (−) The exemption of a correction reaches only the red commit that made it
- **Given** SCN-VER-432, and a later red commit of task A (another attempt, with its own `task.red_ok`) that changes `test_a1` again, with no new answer that grants it; the record's `base` is the first parent of the first red commit only
- **When** step 1 compares the red commits
- **Then** the first red commit's changes are allowed, and the later one is the blocker `a red step changed a test that an earlier step wrote`, naming `test_a1`, the task and that commit; a new answer that grants it, with its own record and `base`, allows it
