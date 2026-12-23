## Purpose
Reports when a contract file that this repository copied from another repository no longer agrees with its source.

## ADDED Requirements

### Requirement: L4-CTR-001 Contracts are configured, off by default
The configuration MUST accept a list `contracts`, empty by default, and MUST refuse at load an unsafe path, branch or remote without repeating a credential.

#### Scenario: SCN-CTR-01 No contracts
- **WHEN** `l4 contracts check` runs and `contracts` is empty
- **THEN** it says so, reads no source and exits 0

#### Scenario: SCN-CTR-02 An unsafe entry is refused
- **WHEN** an entry has a path with `..`, a remote with a token, an `ext::` remote or a branch that starts with `-`
- **THEN** the load fails with exit 2, names the key and does not print the token

### Requirement: L4-CTR-002 Structural differences only
The comparison of two OpenAPI files MUST report each operation that is missing, extra or structurally different, and MUST NOT report wording.

#### Scenario: SCN-CTR-03 A new operation in the source
- **WHEN** the source has an operation that the copy lacks
- **THEN** the report has `missing_in_copy` with its method and path

#### Scenario: SCN-CTR-04 A changed request
- **WHEN** the source adds an optional request field and no longer requires another one
- **THEN** the operation is `differs`, and the pointers name both

#### Scenario: SCN-CTR-05 Wording is no difference
- **WHEN** the two files differ only in descriptions, examples, tags, operation ids, schema names or a trailing slash
- **THEN** nothing is reported

#### Scenario: SCN-CTR-06 A property named like a keyword counts
- **WHEN** the source adds a property named `description` to a schema
- **THEN** the operation is `differs`

### Requirement: L4-CTR-003 Accepted differences stay quiet until they change
The command MUST report as new only a difference that no accepted entry matches in key and content.

#### Scenario: SCN-CTR-07 Accept, then check
- **WHEN** a person accepts the present differences with a reason and nothing changes
- **THEN** the next check exits 0 and counts them as accepted

#### Scenario: SCN-CTR-08 An accepted operation changes again
- **WHEN** the source changes an operation whose difference was accepted
- **THEN** the check reports it as new

#### Scenario: SCN-CTR-09 An agent does not accept
- **WHEN** an agent runs `l4 contracts accept`
- **THEN** it is refused and no file changes

### Requirement: L4-CTR-004 Reports, never repairs, and fails closed
The command MUST NOT write a contract file, and MUST NOT report "no differences" for a source or a copy that it could not read.

#### Scenario: SCN-CTR-10 The source cannot be read
- **WHEN** the fetch fails, or a file is missing, does not parse or is too large
- **THEN** the exit code is not 0 and differs from the one for new differences, and the message names the contract

#### Scenario: SCN-CTR-11 The copy is left alone
- **WHEN** a check finds differences
- **THEN** no file of the working tree has changed
