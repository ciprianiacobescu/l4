# Design

## D1 Import, not a second source of units

About eighteen places read units from this repository. A unit read from elsewhere would need its questions, state and archive
in two repositories. An import makes one ordinary change instead. A person reviews it in a pull request like any spec.

## D2 Configuration

```yaml
spec:
  openspec:
    store: null
    # store:
    #   id: team-plans              # must equal `id` in the store's .openspec-store/store.yaml
    #   remote: git@host:group/plans.git
    #   ref: main                   # a branch
    #   component: web-app          # what this repository is called in the store's task groups
```

`remote` and `ref` follow the rules of the harness for untrusted git values: no credentials in the URL, no `ext::` or
`file://`, no leading `-`. A message never repeats a credential. This is L4's own key. OpenSpec's `store:` line stays
unused: it would make the repository store-only.

## D3 Reading the store

One commit is resolved from `ref` first and every read uses it, with git, without a checkout: a bare repository under
`$L4_CACHE/stores/`, depth 1, the hardened `Git` of `l4.vcs.git`, the caller's own credentials, no prompt.
`--store-dir PATH` reads a local clone instead: its commit `--store-ref` (default `HEAD`), committed content only. Neither
form changes the store's clone: no fetch into it, no checkout, no registry. Symlinks and submodules in the change are
refused, and sizes and file counts are limited. The OpenSpec registry and the XDG folders stay empty (L4-OSP-001).

## D4 Which part belongs to this repository

A level-2 heading of `tasks.md` starts a group. A group belongs to a component when the first non-blank line under its
heading is exactly `<!-- l4:component=<id> -->`. The heading's text is never used to guess. `import` takes every group of
the configured component; with none it refuses and shows the marker line to add. A group without a marker belongs to nobody
(gates, production, sign-off).

`--spec CAPABILITY` (repeatable) picks the spec deltas. When all marked groups belong to this component, the default is all
deltas. When the change also has groups of another component, `--spec` is required, and the message lists the capabilities:
a criterion of another repository could never be proved here.

## D5 Refusals before anything is written

- the store's id is not the configured one, or the change is not open (missing, or archived: say which);
- a change of that name is here already, open or archived;
- a group numbered 0 has an open task (the gates);
- the store's schema for the change (`openspec/schemas/<schema>/schema.yaml` at the commit) has a `review.md` artifact, and the change has no
  `review.md` or no group 0. The verdict itself is free text with a history (a NO-GO and a later GO in one file), so L4 does not
  parse it: the ticked gates are the evidence that a person checked it, and the output says so;
- every task of the selected groups is done already;
- a selected delta has MODIFIED, REMOVED or RENAMED requirements, and this repository has that capability with other text
  than the store's main spec. If this repository lacks the capability, the store's main spec is written as its baseline.

## D6 What is written

Into the working tree, never committed: `openspec/changes/<name>/` with `proposal.md` and `design.md` as they are, the selected
deltas, `tasks.md` with only the selected groups (task text and numbers unchanged, markers kept), a new `.openspec.yaml`
(`schema: spec-driven`), and `store.json`: store id, commit, change, component, selected capabilities, each task's id and text
digest, the names of the omitted groups. `store.json` holds no remote and no local path. Then `validate --strict` runs; if it
fails, everything written is removed again and the messages are shown. Any write failure also removes it.
The output names the omitted groups and says that the store's text is now part of this repository, which matters when the
store is private and this repository is not.

## D7 Return

`l4 store return NAME --evidence TEXT` reads `store.json` and the change at the base branch of `origin` (open or archived), so
only merged work counts. It builds, in a temporary clone at the present commit of `ref`, a commit on branch
`l4-return/<name>-<component>` that ticks the tasks that are done here and adds the evidence (a pull request link or a commit)
to each task line. It refuses when the change has moved to the archive or is gone, when a task's text differs from its digest,
or when nothing is to tick; it never recreates a folder. By default it writes the patch to `--output FILE` or prints it.
`--push` pushes that branch to the store's `remote` and prints the next step. It never opens or merges a pull request, never pushes to
`ref`, and is not allowed with `--store-dir`.

## D8 Left out

Reading the store on a run or in CI, archiving in the store, `references:`, and more than one store.
