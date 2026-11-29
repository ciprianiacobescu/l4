## MODIFIED Requirements

### Requirement: L4-QMD-011 (amendment, the run records the answer it takes)
The run SHALL take the answer at its next push of the unit branch (L4-RACE-001), or the next run reads it, and SHALL record
it then (L4-QMD-012).

#### Scenario: SCN-QMD-31 (amended) An answer during a run names the run, and the run records it
- **Given** the unit branch's ledger has the `run.started` of run R 7 minutes ago with a CI link that the forge calls running
- **When** `l4 questions answer Q-003 --unit A --text …` runs and the run merges it
- **Then** the info line names run R, and the run's ledger holds `question.answered` for Q-003 after `push.merged`
