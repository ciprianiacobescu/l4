## MODIFIED Requirements

### Requirement: L4-RACE-001 (amendment, the answers a merge brings are recorded)
After a merge of answer commits the harness SHALL record the answers it merged (L4-QMD-012), after `push.merged` and
before the push that follows, so that the grants, the label `l4:needs-answers` and `l4 status` read them in the same run.

#### Scenario: SCN-QMD-32 (amended) An answer merged during the run is recorded before the task it held starts
- **Given** a person's answer commit that the run merges while it works on another task
- **When** the merge finishes
- **Then** `question.answered` follows `push.merged` and the task that the question held starts after it
