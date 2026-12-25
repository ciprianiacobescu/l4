## Purpose
The OpenSpec provider lists, validates and archives the OpenSpec changes of the repository that L4 runs in.

## ADDED Requirements

### Requirement: L4-OSP-010 A long requirement does not fail a unit
A strict validation MUST NOT fail only because OpenSpec warns that a requirement text is long. The report MUST keep the message as INFO. Every other WARNING or ERROR MUST still fail it.

#### Scenario: SCN-DET-16 Only the length warning
- **WHEN** `validate --strict` answers `valid: false`, and every WARNING is the length warning of an added, a modified or a main requirement
- **THEN** the report is valid, and holds each message as INFO

#### Scenario: SCN-DET-17 Another warning beside it
- **WHEN** the reply also has a WARNING that a scenario misses its THEN step
- **THEN** the report is not valid, and that WARNING is kept

#### Scenario: SCN-DET-18 A requirement name that quotes the warning
- **WHEN** a requirement is named like the length warning, and its own WARNING is another one
- **THEN** the report is not valid

### Requirement: L4-OSP-011 The pinned OpenSpec and its Node
The harness MUST pin OpenSpec 2.4.2 by default and MUST require Node 22.20.0 or newer when OpenSpec is active. A repository MAY pin 1.14.0 with `spec.openspec.version`.

#### Scenario: SCN-DET-19 A Node that OpenSpec 2 does not run on
- **WHEN** the doctor finds Node 22.12.0
- **THEN** ENV-003 fails and names 22.20.0
