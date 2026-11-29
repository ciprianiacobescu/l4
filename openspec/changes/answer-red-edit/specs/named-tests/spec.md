## MODIFIED Requirements

### Requirement: L4-IMP-082 (amendment, the template version and the shared cap)
The red template's version SHALL be stated as the file has it: 13 when named tests were added, 14 from L4-IMP-095, 15 from
L4-IMP-123. The tests that L4-IMP-123 lets red correct SHALL count with the named tests toward the cap of 5 tests per task.

#### Scenario: SCN-IMP-661 (amended) A sixth test stays refused
- **Given** a grant over nine own tests of one file
- **When** red changes all nine
- **Then** five are granted in path and name order, the other four are listed under `kept` with `more than 5 tests`, and
  the attempt fails naming them
