## MODIFIED Requirements

### Requirement: L4-QMD-009 (amendment, every point of the rule)
The run SHALL record the real actor of every answer at each point of L4-QMD-012: at its start, after a merge of answers and
before each selection of the next task.

#### Scenario: SCN-QMD-36 (amended) A model's answer is recorded with its real actor
- **Given** an answer of the clarifier, one that the delegate accepted and one that an agent gave, merged during the run
- **When** the rule is applied
- **Then** each record has its real actor and none says `by: human`
