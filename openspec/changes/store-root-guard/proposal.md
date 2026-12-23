## Why

L4-OSP-002 requires that the provider checks the root of every OpenSpec reply. The code never did it: only the isolated
XDG folders protected a run. Verified on 2026-12-23 with OpenSpec 1.14.0: in a folder below another OpenSpec root,
`validate <change> --strict --json` exits 0 with `valid: true` for the outer root's change.

A repository that keeps its work in an OpenSpec store (`store:`, no `specs/` or `changes/`) lists no units and says
nothing. Its owner cannot tell that from "no work".

## What Changes

- `OpenSpecCli.run_json` refuses a reply whose root is not this repository (`ForeignRootError`, exit 14).
- `list_units` and the start of a run refuse a store-only repository and name the store.
- Doctor check SPEC-003 reports a store-only repository, an ignored `store:` line and unread `references:`.
- No store is read. Running units from a store is a separate proposal.
