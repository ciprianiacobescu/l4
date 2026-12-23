# Tasks

## 1. The root check (L4-OSP-002)

- [x] 1.1 Tests first in `tests/unit/specs/test_openspec_root.py`: SCN-DET-08 with the recorded reply, each foreign source, malformed roots, a symlinked repository, an error reply without a root.
- [x] 1.2 `ForeignRootError` and `verify_root`, called by `OpenSpecCli.run_json`.

## 2. Store-only repositories

- [x] 2.1 Tests first: SCN-DET-14, SCN-DET-15, unreadable configurations, both forms of `references:`.
- [x] 2.2 `store_reference` and `refuse_store_only` in `src/l4/specs/detect.py`; `list_units` and `require_framework` call the second.
- [x] 2.3 Doctor check SPEC-003, `docs/SPEC.md` and `CHANGELOG.md`.
