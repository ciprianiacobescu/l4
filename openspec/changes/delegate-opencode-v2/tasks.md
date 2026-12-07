Read `design.md` first (D1-D7). Requirements: L4-OCV-014 (rewritten), L4-OCV-021, L4-DLG-016 (amended), L4-DLG-030;
scenarios SCN-OCV-27, SCN-OCV-53..58, SCN-DLG-58, SCN-DLG-154..158 (`specs/`). Run single test files only
(`uv run --frozen pytest <file> -q -p no:cacheprovider`), never a directory, never two runs at once. Each group writes its
tests first, runs them, sees them fail for the right reason, then changes the code.

## 1. Spec

- [x] 1.1 `docs/SPEC.md` (L4-OCV-014, L4-OCV-021, L4-DLG-015, L4-DLG-016, L4-DLG-030, the adapter row, the sample, L4-OCV-005's
  sentence, SCN-OCV-27, SCN-OCV-53..58, SCN-DLG-58, SCN-DLG-154..158, change-table row 148), CHANGELOG `## Unreleased`,
  this change; `scripts/check_spec.py docs/SPEC.md` and `openspec validate delegate-opencode-v2 --strict` pass.

## 2. The read-only configuration (D1, D2, L4-OCV-014)

- [x] 2.1 Tests first in `tests/unit/agents/test_opencode_v2_read_only.py`: the `permissions` and `lsp` of the paid and the
  free model equal the probe's fixtures (`tests/fixtures/recorded/opencode/2.2.6/read-only-*.config.json`, `RESULT_DIR`
  substituted), `agents.build.steps` is 25 (the fixtures say 40: the probe's own bound), `options.tools` and `options.steps`
  change nothing, implement and judge configurations are byte-identical to before and have no `lsp`.
- [x] 2.2 `_permissions` and `config_content_v2` get the read-only branch; `step_bound` returns `READ_ONLY_STEPS`.

## 3. The run and the reply check (D3, D5, L4-OCV-021)

- [x] 3.1 Tests first (same file and `test_opencode_v2_run`'s fake runner): the started process gets the read-only
  `OPENCODE_CONFIG_CONTENT`, the request's cwd, the isolation variables and no `GITHUB_TOKEN`, `CI_JOB_TOKEN` or
  `L4_FORGE_TOKEN` (the request's environment is `build_agent_env` of a host that holds them); no result file is created
  or read; a completed `skill`, `shell` or `write` call fails the reply; a denial and a `No tool named` error do not; the
  stream lines come from the probe's recorded events. Invert the tests that asserted the refusal
  (`test_a_read_only_request_is_refused_before_anything_starts`, `test_no_read_only_configuration_or_bound_exists`,
  `test_the_adapter_has_no_read_only_parse`).
- [x] 3.2 Remove `_refuse_read_only` and its three calls; `run` takes the read-only branch (`judge` false, no result file);
  `parse(read_only=...)`; `_scan_v2` keeps a `No tool named` error out of `ran`.

## 4. The environment-file mask (D4, L4-DLG-030)

- [x] 4.1 Tests first in `tests/unit/delegate/test_worktree_mask_env.py` (the pass-level cases that need a v2 delegate to load are in `test_v2_delegate.py`, group 6): the pure function (a root `.env`, `.ENV.Local`,
  `prod.env`, a nested `a/b.env.bak`, a link named so, a directory named `x.env` kept, `.git` untouched, a link not
  followed), the pass (a v2 delegate's cwd has none, the git tree still reads them; a v1 call then a v2 call in one pass: v1
  keeps `.env`, v2 does not; both trees are removed), the mask raising (no process starts, no tree cached or left).
- [x] 4.2 `mask_env_files` in `src/l4/agents/opencode_v2.py`; `_detached(env_masked=True)`, its own cached tree and its
  cleanup; `_call` asks for it for a `cli_major: 2` opencode delegate.

## 5. The major (D6, L4-DLG-016)

- [x] 5.1 Tests through the real `_binary` (`tests/unit/delegate/test_v2_delegate.py`): a `cli_major: 2` profile on a binary
  that reports v1, and a `cli_major: 1` profile on one that reports v2, fail `binary` with the major text; a pass with
  either escalates with `no delegate profile is usable:` and records no deferral. Say in the report where the rule lives
  (no code change expected).

## 6. The load check (D7, its own commit)

- [x] 6.1 Tests first: a configuration with `delegate.enabled: true` and `roles.delegate: [<v2 profile>]` loads; a v1
  delegate loads; a v2 profile in the other roles is unaffected; invert `test_a_v2_profile_in_roles_delegate_is_refused_by_name`.
- [x] 6.2 Remove `_v2_profile_is_not_a_delegate`; `docs/runbook.md` says a v2 profile may be a delegate and drops the
  refused-at-load row.
