# Tasks

## 1. The length warning (L4-OSP-010)

- [x] 1.1 Tests first: SCN-DET-16, SCN-DET-17 and SCN-DET-18; a requirement name that contains the sentence; a changed sentence; an invalid reply without issues; not strict.
- [x] 1.2 The waiver in `src/l4/specs/openspec.py` (D1).

## 2. OpenSpec 2.4.2

- [x] 2.1 A script in `scripts/dev/` that records the replayed cases, the recordings of 2.4.2, and the replay tests for both versions (D3).
- [x] 2.2 Tests first, then Node 22.20.0 in the doctor, the provisioning and `prereqs.sh`, compared with all three parts (SCN-DET-19).
- [x] 2.3 The pin in the code, `prereqs.sh`, the skill and the tests (D2).
- [x] 2.4 Fix units and follow-ups that L4 writes pass `validate --strict` of 2.4.2 in the live contract test, also when a finding's scenario has no WHEN or THEN step.

## 3. Documents

- [x] 3.1 `docs/SPEC.md` (L4-OSP-001, L4-OSP-010, scenarios, ENV-003, versions), `docs/runner/README.md` and `CHANGELOG.md` with the upgrade note.
