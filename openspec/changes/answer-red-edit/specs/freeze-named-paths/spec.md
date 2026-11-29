## MODIFIED Requirements

### Requirement: L4-IMP-015 (amendment, red reads the same answers)
A red step SHALL read the answers that L4-IMP-015 reads, through one eligibility function that green and red both call;
L4-IMP-123 says what red may do with them. The ledger record SHALL be matched by the question's id, the `fix_unit` of the task's
context and the digest, so that a parent's Q-001 does not grant a fix unit's Q-001.

#### Scenario: SCN-IMP-659 (amended) An answer that does not grant gives red nothing
- **Given** an answer that the ledger does not hold, one edited after it was recorded, a clarifier's or a delegate's, one of
  kind `verdict` or `harness`, one that does not hold the task, or one that does not name the file
- **When** red changes an own test in place
- **Then** no file is opened for red and the attempt fails as in SCN-IMP-655
