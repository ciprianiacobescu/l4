## MODIFIED Requirements

### Requirement: L4-IMP-002 (amendment, green's red ids)
The green gate run of L4-IMP-002 (b) SHALL require that every red test of the task passes: those of the latest red step and
those of every earlier red step in the task's window (L4-IMP-124). The red step MAY change the task's own earlier red
tests that a person's answer names (L4-IMP-123).

#### Scenario: SCN-IMP-665 (amended) Green fails while an earlier red test of the task fails
- **Given** a task with two red steps in its window and a failing test of the first
- **When** green runs its gate
- **Then** green fails with `red tests still failing` naming the first step's test

### Requirement: L4-IMP-048 (amendment, a third exemption)
After `classify_red` accepts a red step, the harness SHALL compare every test that existed at the step's base in each test
file the step changed (L4-IMP-045..047). A `[test-infra]` task, the task's stale tests and the task's own earlier red tests
that a person's answer grants (L4-IMP-123) SHALL be exempt. Every other test stays protected, with the reason it has today.

#### Scenario: SCN-IMP-655 (amended) A test that exists at the unit's base commit stays protected
- **Given** a red step of task A whose person's answer names a file that holds a test of the unit's base commit
- **When** red changes that test
- **Then** the attempt fails and the test stays as it was: as `no new test` or `red broke existing tests` when the verdict does not accept the step, and with `guard.test_tamper{phase: "red", rule: "pre-existing test", action: "rejected"}` when it does (the order of L4-IMP-048)
