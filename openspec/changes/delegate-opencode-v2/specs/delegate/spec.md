## Purpose

A v2 delegate reads a checkout that has no environment file, runs on its profile's pinned OpenCode major, and the
amended text of the opencode delegate says what the `read` denials cover.

## MODIFIED Requirements

### Requirement: L4-DLG-015 (amendment, a v2 profile serves the delegate)
The last sentence of L4-DLG-015 SHALL read: an `opencode` profile with `options.cli_major: 2` serves the delegate as
L4-OCV-014 and L4-OCV-021 say. A configuration that names such a profile in `roles.delegate` SHALL load.

#### Scenario: SCN-OCV-27 (+) A v2 profile in roles.delegate loads, and the adapter serves a read-only request
- **GIVEN** `roles.delegate: [oc2]` with `oc2` an `opencode` profile with `options.cli_major: 2`
- **WHEN** the configuration loads
- **THEN** it loads and `roles.delegate == ["oc2"]`

### Requirement: L4-DLG-016 (amendment, the v2 shape, the `.env` sentence and the major)
L4-DLG-016 SHALL say, in place of "so a `.env` file stays unreadable", that the `read` permission keeps the `*.env` and
`*.env.*` denials after its allow so that the `read` tool refuses such a file, that those denials do not stop `grep` or
`glob` (their permission resource is the search pattern, not the path), that on the pinned v1 1.18.34 they match the
contents of a `.env` file (not changed by this change), and that a v2 delegate's checkout has none (L4-DLG-030). It SHALL
say that an `opencode` delegate with `options.cli_major: 2` is run as L4-OCV-014 and L4-OCV-021 say, and in place of
"only on the pinned OpenCode major (1)" that the delegate runs only on its profile's own pinned major (1 for a
`cli_major: 1` profile through `opencode`, 2 for a `cli_major: 2` profile through `opencode2`): a binary of the other major
fails the profile's `binary` probe step with the major text (L4-OCG-002) and the question escalates, it does not defer.

#### Scenario: SCN-DLG-58 (+) The opencode delegate's configuration denies all but reading
- **GIVEN** a delegate request for a `cli_major: 1` profile
- **WHEN** the adapter builds the command and the configuration
- **THEN** the argv holds `run --pure --format json -m <model> --dir <worktree>` and the permission map allows only
  `read`, `glob`, `grep` and the private directory, as before this change

#### Scenario: SCN-DLG-158 (−) A binary of the other major makes the profile unusable, and the question escalates
- **GIVEN** a `cli_major: 2` profile on a binary that says `opencode 1.18.34`, and a `cli_major: 1` profile on one that
  says `opencode v2.2.6`
- **WHEN** each is probed and a pass reaches a question with each as the only delegate
- **THEN** each fails its `binary` step with the major text, no call is made, the question escalates with
  `no delegate profile is usable:` and that reason, and nothing is deferred

## ADDED Requirements

### Requirement: L4-DLG-030 A v2 delegate's checkout has no environment file.
Before an `opencode` delegate with `options.cli_major: 2` runs, the harness SHALL remove from the detached worktree's
checkout, besides what L4-DLG-016 removes, every file whose basename matches `*.env` or `*.env.*`, case-insensitively (a
file named `.env` included, at the root of the checkout or below it), and every symlink with such a name wherever it is,
because the `read` denials of those patterns do not stop `grep` or `glob`, whose permission resource is the search
pattern, not the path [V, 2.2.6]. It SHALL NOT follow a link, enter `.git`, remove a directory, or touch the git tree
(`HeadTree`, which the claim checks resolve against) or the main checkout. That checkout is a tree of its own, separate
from the instruction-masked one that an opencode delegate of `cli_major` 1 or a Copilot delegate reads in the same pass,
which keeps its environment files: v1 behaviour SHALL NOT change. If removing a file raises, the call SHALL NOT start:
the worktree is removed, no tree is kept for a later call, and the question is deferred as after a failed call
(`error`), so a lasting failure escalates at `delegate.max_attempts_per_question` and the unit keeps its exit code. Every
tree a pass made SHALL be removed at its end.

#### Scenario: SCN-DLG-154 (+) A v2 delegate's checkout has no environment file, so a grep finds no canary
- **GIVEN** a committed tree with `.env`, `config/.env.local`, `Prod.ENV`, `a/b.env.bak` and `.ENV.Local` holding a
  canary, and `notes.md`, `src/environment.py` and a directory `x.env/` with a file
- **WHEN** a `cli_major: 2` delegate's checkout is made
- **THEN** the five files are gone, the others stay, a recursive search finds no canary, and `HeadTree` still reads them

#### Scenario: SCN-DLG-155 (−) A link named like an environment file is removed, not followed
- **GIVEN** links named `prod.env` and `shared.env.d` to a file and a folder outside the tree
- **WHEN** the checkout is made
- **THEN** both links are gone and the file and the folder are untouched, and `.git` is unchanged

#### Scenario: SCN-DLG-156 (−) A mask that fails stops the call before it starts
- **GIVEN** a `cli_major: 2` delegate whose removal raises
- **WHEN** the pass makes the call
- **THEN** no request is made, the worktree is removed, no tree is cached, and the question is deferred and stays open

#### Scenario: SCN-DLG-157 (+) A v1 delegate keeps its environment files while a v2 delegate in the same pass does not
- **GIVEN** a committed `.env` and `docs/AGENTS.md`, and a chain `[delegate-v1, delegate-v2]` whose first call hits a limit
- **WHEN** the first call's limit moves the pass on to the second
- **THEN** the v1 call's checkout has `.env` and no `docs/AGENTS.md`, the v2 call's has neither, and both trees are
  removed at the end
