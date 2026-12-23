## Purpose
The OpenSpec provider lists, validates and archives the OpenSpec changes of the repository that L4 runs in.

## ADDED Requirements

### Requirement: L4-OSP-002 OpenSpec reads this repository only
The provider MUST refuse a CLI reply whose root is not this repository, and MUST refuse a store-only repository by name.

#### Scenario: SCN-DET-08 The root of an ancestor is refused
- **WHEN** a CLI reply names the root of a folder above the repository
- **THEN** `ForeignRootError` is raised (exit 14), also when the reply says the change is valid

#### Scenario: SCN-DET-14 A store-only repository is refused by name
- **WHEN** the units are listed and the configuration has `store: team-plans`, with no own `specs/` or `changes/`
- **THEN** exit 14 names `team-plans` and the way out, and SPEC-003 fails

#### Scenario: SCN-DET-15 A repository beside a store runs its own units
- **WHEN** the units are listed, and the repository has `store: team-plans` and an own change
- **THEN** the own change is listed, and SPEC-003 passes and says that the store is ignored
