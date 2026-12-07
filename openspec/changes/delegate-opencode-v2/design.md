## Context

Read at origin/amaster 90c7349b (release 0.4.62). Labels: [V] verified by a live probe of `@opencode/cli` 2.2.6 or by
reading the code, [I] inferred, [U] not verified.

- `PermissionPolicy("read_only")` is built in one place, `delegate/run.py` `_requests` [V]. The v2 adapter refuses it in
  three places (`step_bound`, `build_command`, `run`, all through `_refuse_read_only`) and `parse` takes no `read_only`
  [V]. A configuration check (`_v2_profile_is_not_a_delegate`, `config/schema.py`) refuses the profile in
  `roles.delegate` at load [V].
- v1's read-only branch is `config_content` in `agents/opencode.py`; its reply check is `_attach_result` (`read_only`): the
  tools that ran outside `READ_TOOLS` void the run, a refused call does not, `attach_read_only_reply` takes the last
  top-level object [V].
- The delegate's checkout is `_Pass._detached(masked=True)` for the adapters of `MASKED_TREE_ADAPTERS` (`opencode`,
  `copilot-cli`): one cached tree per pass, `mask_instruction_files` removes the nested instruction files and every
  symlink [V]. The environment of the call is `build_agent_env`, which holds no credential variable at all (the forge
  token, `CI_JOB_TOKEN`, `GITHUB_TOKEN` are never in it) [V].
- The major gate is the `binary` probe step: `_binary` reads `--version` and compares it with `SUPPORTED_MAJORS` under
  the key `profile_cli` gives (`opencode` for v1, `opencode2` for v2) [V]. A probe step that fails makes the profile
  unusable; the delegate escalates with `no delegate profile is usable:` (SCN-DLG-60) [V].

## Goals / Non-Goals

Goals: a `cli_major: 2` profile answers delegate questions, read-only, with no weaker guarantee than a v1 delegate has.
Non-goals: see "Not in this change".

## Decisions

### D1. The read-only permissions on v2 (L4-OCV-014)

The `permissions` array is exactly, in this order (the last matching rule wins):
`{*,*,deny}`, `{read,*,allow}`, `{read,*.env,deny}`, `{read,*.env.*,deny}`, `{glob,*,allow}`, `{grep,*,allow}`,
`{external_directory,*,deny}`, `{external_directory,<result>/**,allow}`, `{external_directory,<result>/*,allow}`, with the
top-level key `"lsp": false`. It is identical for a paid and a free model: the probe ran the free tier with it and got no
403 (the 403 of v1 came from a removed `bash` or `read`, which v2 does not do here). It has no `shell`, `edit`, `write`,
`patch`, `webfetch`, `websearch`, `question`, `skill`, `subagent`, `todo`, `schedule` or `artifact` allow, so each is
refused by the first rule. `options.tools` is ignored in this mode, as on v1: a tools list can only widen it. The action
strings are free-form on v2 (an unknown one is accepted silently), so a test pins the exact array against the probe's
configuration (the fixture is a copy of the probe's file, `RESULT_DIR` as the placeholder).

### D2. The step bound is a fixed 25 (L4-OCV-014)

`agents.build.steps` is 25 in read-only mode (the probe's maximum of 69 runs was 15, median 2, p90 6). `options.steps`
does not apply. A run that reaches 25 steps is never `ok` (the rule of L4-OCV-006, whatever the export says): its status is
`error`, or `permission_blocked` when a call was refused, and the detail starts with `step_bound:`. The delegate takes both
as it takes any adapter error (`StructuredResult("error")`, `run.py` `_ask`): the question is asked again after
`RETRY_AFTER_S` (300 s), and escalates with `delegate attempts used (<n>)` at `delegate.max_attempts_per_question`.

### D3. The v2 delegate run (L4-OCV-021)

The process's cwd is the request's `cwd`, the delegate's detached, masked worktree (v2 has no `--dir`); the environment is
the request's (for the delegate `build_agent_env`, so no forge or CI token) with the isolation of every v2 call on top:
an empty `XDG_CONFIG_HOME`, the call's own empty `XDG_STATE_HOME`, `--standalone`, the five disable switches,
`OPENCODE_CONFIG_CONTENT`, and the `XDG_DATA_HOME` rule of L4-OCV-017. No tool server: the native configuration has no
`mcp`. The result file is neither created nor read. The export runs as for any run.

### D4. The environment-file mask (L4-DLG-030)

The `read` denials of `*.env` and `*.env.*` do not stop `grep` or `glob` (their permission resource is the pattern) [V], on
v2 and on the pinned v1. For a `cli_major: 2` delegate the checkout therefore also loses every file whose basename matches
`*.env` or `*.env.*`, case-insensitively, and every symlink named so, anywhere including the root (the root `.env` is the
usual case, so the rule of `mask_instruction_files`, which spares the root's own instruction files because the isolation
switches cover them, is not inherited). Links are never followed, `.git` is not entered, the git tree (`HeadTree`) and the
main checkout are untouched, so a claim that cites such a file still resolves. This tree is its own: a v1 opencode or a
Copilot delegate in the same pass keeps reading the instruction-masked tree, which keeps its environment files, so v1
behaviour does not change. A pass can hold two trees, and both are removed at the end. If the mask raises, the worktree
is removed, nothing is cached and no process starts: the call ends as a failed one (`error`), so the question is deferred,
the attempt counts and a lasting failure escalates. (An `OSError` that went up would end the run with an internal error,
on every run: the hook catches a git failure only.)

### D5. The reply check (L4-OCV-021)

The reply is the last top-level JSON object of the text after the last tool call, else of the whole reply text
(`attach_read_only_reply`, as v1). The run fails the reply when a tool call completed that is not `read`, `glob` or `grep`,
a `skill` call included: v2 offers `skill` under a deny and a call to it errors with `Unable to load skill` [V]; the list of
exempt errors is closed, so that call counts. A call refused before it ran (`Permission denied: <action>`,
`cannot ask the user for permission`) and a call to a tool the request did not offer (`No tool named "<x>" is currently
available`) did nothing and count as neither. The scan that implement and judge runs share does not change: `denials` and
the statuses of those modes are what they were; the unknown-tool error only stays out of the list of tools that ran, which
only this check reads.

### D6. The major (L4-DLG-016)

No delegate-specific code. `_binary` already checks the `--version` major against the pinned major under the key of the
profile's CLI, so a `cli_major: 2` profile on a v1 binary fails the `binary` step with the text of `MAJOR_WORDS["opencode2"]` (it names `opencode2`, v2 and `@opencode/cli`), and the delegate escalates. The change adds tests through the
real `_binary` for both directions and states the rule in L4-DLG-016.

### D7. The load check goes last (L4-OCV-014)

`_v2_profile_is_not_a_delegate` is removed in its own commit after D1 to D6 are implemented and tested, so that no commit
of the branch lets a profile reach an adapter that cannot serve it. A `cli_major: 2` profile in the other roles is
unaffected, and a `cli_major: 1` delegate loads as before. The tests that asserted the refusals are inverted, not deleted.

## Not in this change

- v1's `grep` reads `.env` contents (the same pattern-resource behaviour, [V] 1.18.34): a follow-up decides whether v1's
  delegate checkout also removes `*.env` files. L4-DLG-016's sentence "so a `.env` file stays unreadable" is reworded to say
  what the `read` denials do and where they stop.
- A live delegate question end to end in a consumer's pipeline [U]. What was run on Linux (2.2.6, bubblewrap, in a
  container): the pass's own `_call`, with the real masks, sandbox, adapter and process runner. The environment-file
  contents never appeared, paths outside the checkout were refused and the checkout did not change. A scripted model
  then made 26 forbidden calls: all were refused, and a control run that allowed everything let shell, write, edit and
  webfetch through [V]. Stubbed there: the pass's constructor, the profile choice, the questions file, the ledger and the
  citation check.
- The free models of the owner's own consumers on v2 read-only (two were unavailable during the probe) [U].
- `list` is not an action and `lsp` is not a tool: nothing else of v2's surface is probed.

## Risks

- Action strings are free-form: a future v2 that renames `shell` or `skill` leaves the first rule (`*:* deny`) to refuse
  it, and the reply check fails a run that completed one. The pin (2.2.6) moves only by a release that re-reads this.
- A model that greps for the contents of a secret under another name (`secrets.json`, `.envrc`) is not stopped: the mask is
  `*.env` and `*.env.*`, the names the `read` denials carry. The delegate's checkout is a unit's own tree and the same
  files are in the repository the model is asked about.
- `skill` is offered to the model under the deny: a model that calls it spends a step and fails the reply; it is asked
  again, and escalates after the attempts.
