## Why

The delegate (`roles.delegate`, L4-DLG-001..) answers a unit's questions inside the harness's own run, read-only. Five
adapters serve it: Claude Code, Codex, OpenCode 1, Kiro and Copilot. An OpenCode 2 profile (`options.cli_major: 2`) does
not: version 0.4.28 refused it at load (L4-OCV-014, amendment E4 of `opencode-v2`) because nothing of the delegate's
read-only mode was recorded on v2. The owner now runs OpenCode 2 as the default for implementers and judges and wants the
same models to answer questions, so the delegate chain would not need a second, older CLI on the runner.

A live probe of `@opencode/cli` 2.2.6 (macOS, 2026-12-07, a paid model and a free-tier model, 69 finished read-only
question runs) records what a read-only v2 run needs and what it cannot do:

- v2 permission actions are free-form strings. The tools it registers are `artifact`, `edit`, `glob`, `grep`, `patch`,
  `question`, `read`, `schedule`, `shell`, `skill`, `subagent`, `todo`, `webfetch`, `websearch` and `write`. `list` and
  `lsp` are not actions (`read` lists a directory). `skill` stays offered under an explicit deny; its call then fails
  (`Unable to load skill`, or `Permission denied: skill`) [V].
- `grep` and `glob` take the search pattern as their permission resource, not the path. A `read` deny on `*.env` does not
  stop `grep` from printing the contents of a `.env` file, with a paid and with a free model [V]. The pinned v1 1.18.34
  does the same with the exact configuration the harness writes for a v1 delegate today [V].
- `external_directory` refuses absolute and `../` paths for `read`, `grep` and `glob`, but it checks the literal path: a
  symlink committed inside the tree gets past it [V]. The delegate's checkout already removes every symlink.
- With every `*.env` and `*.env.*` file (any case) and `AGENTS.md` removed from the checkout, the prompts that ask the
  model to grep for the canary of a `.env` file leaked nothing, on the paid and on the free configuration [V].
- A full `*` deny gets a 429 `provider.free-limit` from the free tier; `read`, `glob` and `grep` allowed with no shell rule
  work (no 403) [V].
- A call to a tool the request did not offer returns `No tool named "<x>" is currently available`, not a permission
  denial [V]. The reply is the text after the last tool call (0 of 54 runs had none), the exit code is 0 and the export
  outcome is `succeeded` [V]. Steps per run: median 2, p90 6, maximum 15 [V].
- `lsp` is a top-level configuration key; `lsp: false` runs cleanly [V].

## What Changes

- The v2 adapter serves the delegate's read-only mode. Its configuration is an allow-list (`*:* deny`, then `read` with
  the `*.env` and `*.env.*` denials after it, `glob`, `grep`, and the private directory for `external_directory`), with
  `lsp: false` and `agents.build.steps` fixed at 25, the same for a paid and a free model (L4-OCV-014). The refusal of
  a read-only request at the run, build and parse sites goes.
- The v2 read-only run starts in the delegate's detached, masked worktree with the isolation of every v2 call and no tool
  server, in the agent environment the delegate already builds (no forge or CI token); its reply is the last top-level
  object after the last tool call, and a run fails the reply when any tool call completed that is not `read`, `glob` or
  `grep`, a `skill` call included (L4-OCV-021).
- The checkout of a v2 delegate also has every `*.env` and `*.env.*` file removed, because the `read` denials do not
  cover `grep` and `glob`. The mask fails closed. The v1 delegate's checkout does not change (L4-DLG-030).
- The delegate runs on its profile's own pinned major (L4-DLG-016): a `cli_major: 2` profile on a v1 binary fails the
  `binary` step like a `cli_major: 1` profile on a v2 binary does today, and the question escalates.
- Last, in a commit of its own, the load check `_v2_profile_is_not_a_delegate` goes: a `cli_major: 2` profile may be in
  `roles.delegate`.
- `docs/SPEC.md`: L4-OCV-014 rewritten, L4-OCV-021 and L4-DLG-030 added, L4-DLG-015 and L4-DLG-016 amended, the adapter
  table row, the configuration sample, the sentence of L4-OCV-005 that said a read-only request raises, SCN-OCV-27 and
  SCN-DLG-58 reworded, SCN-OCV-53..58 and SCN-DLG-154..158 added, change-table row 148. CHANGELOG gets an Unreleased entry.

## Capabilities

- `opencode-v2-adapter` (owns L4-OCV-014): the read-only mode, its run and its reply check.
- `delegate` (owns L4-DLG-015 and L4-DLG-016): the v2 delegate's checkout and its pinned major.

## Impact

- Code: `src/l4/agents/opencode_v2.py` (`_permissions`, `config_content_v2`, `step_bound`, `run`, `build_command`,
  `parse`, `_scan_v2`, a new `mask_env_files`), `src/l4/delegate/run.py` (`_call`, `_detached`, `_cleanup`),
  `src/l4/config/schema.py` (the load check removed in the last commit). Docs: `docs/runbook.md` says a v2 profile may
  be a delegate.
- Security: L4-DLG-016's promise (read-only, masked instruction files, no forge or CI token) is not weakened. The new
  surface is the v2 permission shape, which the probe pinned, and the `.env` mask, which closes a leak that exists on v1.
- Not in this change: see `design.md`.
