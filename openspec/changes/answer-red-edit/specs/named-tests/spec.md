## MODIFIED Requirements

### Requirement: L4-IMP-082 (amendment, the template version)
The red template's version SHALL be stated as the file has it: 13 when named tests were added, 14 from L4-IMP-095, 15 from
L4-IMP-123. The tests that L4-IMP-123 lets red correct are no named tests and SHALL NOT count toward the cap of 5 tests per
task.

#### Scenario: SCN-IMP-661 (amended) Nine own tests are corrected with one answer
- **Given** a grant over nine own tests of one file and a task text that names five existing tests
- **When** red changes all nine own tests in place
- **Then** all nine are granted, nothing is listed under `kept`, and the five named tests keep their cap of 5
