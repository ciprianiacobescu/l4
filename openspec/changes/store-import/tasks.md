# Tasks

Write each group's tests first and see them fail.

## 1. Configuration (L4-STO-001; D2)
- [x] 1.1 Tests, then `spec.openspec.store` in `src/l4/config/schema.py`, the committed schema files that a test keeps in step, and the reference configuration in `docs/SPEC.md`.

## 2. Reading and selecting (L4-STO-002, L4-STO-003; D3, D4)
- [ ] 2.1 Tests with local git repositories, then the reader (remote and `--store-dir`) in `src/l4/store/`.
- [ ] 2.2 Tests, then the pure selection of groups and capabilities.

## 3. Import (L4-STO-004, L4-STO-005; D5, D6)
- [ ] 3.1 Tests, then the refusals, the writer with its clean-up, `l4 store list` and `l4 store import`.

## 4. Return (L4-STO-006; D7)
- [ ] 4.1 Tests, then `l4 store return`.

## 5. Documents
- [ ] 5.1 `docs/SPEC.md` (requirements and scenarios), `docs/runbook.md`, `CHANGELOG.md` under Unreleased.
