# Design

## D1. One place, and it fails closed

`OpenSpecProvider.validate` is the only reader of `validate --json`; every caller (intake, preconditions, fix units,
archive, plan checks, store import) uses its report. The waiver lives there and nowhere else.

- `_issue` turns a WARNING into INFO when its whole message matches the length rule: an optional `ADDED "<name>": ` or
  `MODIFIED "<name>": ` prefix, then the exact sentence of OpenSpec with any number as the limit, to the end of the text.
  A requirement name is text of the unit, so a part match is not enough.
- With `--strict`, `item.valid` is false because of the warning. The report is valid when the CLI says so, or when at
  least one issue was waived and no ERROR or WARNING is left. A reply that is invalid with no waived issue stays invalid.
- Without `strict` nothing changes: a warning does not fail there.
- OpenSpec may change the sentence. Then the rule fails units again, visibly; it never hides another problem.

Rejected: dropping `--strict` and judging the levels in L4. It would lose the checks that exist only in strict mode.
Rejected: a configuration key. No repository gains from failing on length, and a person sees the message in OpenSpec.

## D2. The pin

`OPENSPEC_VERSION`, `prereqs.sh`, the skill's `npx` line and the specification name 2.4.2. `spec.openspec.version` still
overrides it, so a repository can stay on 1.14.0; both versions must work. The minimum Node is 22.20.0 for either,
because the harness installs 22.23.0 anyway and one number is easier to check. The doctor must compare all three parts
of the version: 22.12 satisfies "22" and does not run OpenSpec 2.

## D3. Recorded replies

`tests/fixtures/recorded/openspec/2.4.2/` holds the cases that unit tests replay, recorded from the real CLI by a script
in `scripts/dev/`, with the repository path replaced by `{{REPO}}`. The tests that replay a case run for both versions.
The recordings of 1.14.0 are not changed.
