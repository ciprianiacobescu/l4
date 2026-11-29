## MODIFIED Requirements

### Requirement: L4-QMD-008 (amendment, when the answer is recorded)
`l4 questions answer` and `accept` SHALL write no ledger event. The run SHALL record `question.answered` for the answer as it
does for a hand edit, at its next push of the unit branch or at its next start (L4-QMD-012).

#### Scenario: SCN-QMD-32 (amended) The run records the answer at its next push
- **Given** an answer that `l4 questions answer` pushed while a run works on the unit
- **When** the run merges it at its next push
- **Then** `question.answered` is in the run's ledger after `push.merged`
