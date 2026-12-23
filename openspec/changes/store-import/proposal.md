## Why

Some changes concern several repositories, so their specs live in a shared OpenSpec store. L4 runs only the changes of the
repository it is in. OpenSpec's `store-optional` layout keeps a repository's own `openspec/` and puts a store beside it;
L4 has no way to take work from that store.

## What Changes

- `spec.openspec.store` names one store. It is not set by default, and without it nothing changes.
- `l4 store list` and `l4 store import` bring one repository's part of a store change into this repository, at one
  recorded commit, as an ordinary OpenSpec change. Everything after that (review, plan, run, archive) is as today.
- `l4 store return` prepares the ticked tasks for the store. It never archives a store change.
