## Purpose
Brings this repository's part of a change that lives in a shared OpenSpec store into this repository, and prepares the result for the store.

## ADDED Requirements

### Requirement: L4-STO-001 A store is optional
Without `spec.openspec.store` L4 MUST behave as before, and `l4 store` MUST refuse with the key to set.

#### Scenario: SCN-STO-01 No store is configured
- **WHEN** `l4 store list` runs without the key
- **THEN** it exits 2, names `spec.openspec.store` and reads nothing

#### Scenario: SCN-STO-02 The own units are unaffected
- **WHEN** a store is configured and the units are listed
- **THEN** only the changes of this repository are listed, and no store is read

### Requirement: L4-STO-002 Only marked groups are imported
The import MUST select task groups by the component marker only.

#### Scenario: SCN-STO-03 One of two components
- **WHEN** a change has a group of this component, a group of another one and an unmarked group
- **THEN** only this component's group is written, with its task numbers and text unchanged, and the omitted groups are named

#### Scenario: SCN-STO-04 No marker
- **WHEN** a heading names this repository but has no marker
- **THEN** the import refuses, shows the marker line and writes nothing

#### Scenario: SCN-STO-05 The capabilities of a shared change must be named
- **WHEN** the change also has groups of another component and no `--spec` is given
- **THEN** the import refuses and lists the capabilities

### Requirement: L4-STO-003 One commit, read only
Every file of an import MUST come from one commit that `store.json` records, and the store's clone MUST stay unchanged.

#### Scenario: SCN-STO-06 A local clone with uncommitted edits
- **WHEN** `--store-dir` names a clone whose working tree has edits
- **THEN** the committed text is imported, and the clone's files, branches and index are unchanged

#### Scenario: SCN-STO-07 A symlink in the change
- **WHEN** a file of the store's change is a symlink
- **THEN** the import refuses and writes nothing

### Requirement: L4-STO-004 Refuse work that is not ready
The import MUST refuse a change with open gates, without a review and gates where its schema asks for a review, or whose name exists here.

#### Scenario: SCN-STO-08 An open gate
- **WHEN** group 0 has an unticked task
- **THEN** the import refuses and names the task

#### Scenario: SCN-STO-15 The review is missing
- **WHEN** the change's schema has a review artifact and the change has no `review.md`, or has no group 0
- **THEN** the import refuses and says which one is missing

#### Scenario: SCN-STO-09 A duplicate name
- **WHEN** this repository has an open or archived change of that name
- **THEN** the import refuses and changes nothing

### Requirement: L4-STO-005 The result is a valid change or nothing
After an import the change MUST pass strict validation, and a failed import MUST leave no file behind.

#### Scenario: SCN-STO-10 A shared requirement is modified
- **WHEN** a selected delta modifies a capability that this repository lacks
- **THEN** the store's main spec is written as the baseline and the change validates and archives

#### Scenario: SCN-STO-11 The baselines differ
- **WHEN** this repository has that capability with other text
- **THEN** the import refuses and names the capability

#### Scenario: SCN-STO-12 Validation fails
- **WHEN** the imported change does not validate
- **THEN** every file that the import wrote is removed and the messages are shown

### Requirement: L4-STO-006 Return ticks, never archives
The return MUST tick only tasks that are done on this repository's base branch and unchanged in the store, and MUST NOT archive, merge or push without `--push`.

#### Scenario: SCN-STO-13 Merged work
- **WHEN** the change is archived on the base branch with all tasks done
- **THEN** the patch ticks exactly those tasks, adds the evidence and touches no other line

#### Scenario: SCN-STO-14 The store moved on
- **WHEN** the store archived the change or changed a task's text
- **THEN** the return refuses, names it and recreates nothing
