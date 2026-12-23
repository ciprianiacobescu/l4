## Why

A contract that several repositories need (an OpenAPI file, for example) is often copied by hand. Nothing tells the owner
of a copy that the source changed. A replay over six months of one real pair of repositories, done on 2026-12-23, raised
seven alerts, and every difference still open was structural. New routes were missing from the copy for 12 hours, and a
changed request for 53 days. Copying the source over the copy is not a fix: the source lacked two operations that the code
has, so a whole-file copy removed live routes.

## What Changes

- `.l4/config.yaml` gets an optional list `contracts`. It is empty by default, and an empty list changes nothing.
- `l4 contracts check` compares each copy with its source and reports the differences that nobody has accepted.
- `l4 contracts accept` records the present differences of one contract, with a reason.
- The command reports. It never writes a contract file, opens a pull request or starts an agent.
