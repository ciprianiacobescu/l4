## Purpose

The OpenCode 2 adapter serves the delegate's read-only mode: a fixed allow-list configuration, a run in the delegate's
masked checkout with the isolation of every v2 call, and a reply that a completed tool outside the read set voids.

## MODIFIED Requirements

### Requirement: L4-OCV-014 (amendment) An OpenCode v2 profile serves the delegate read-only.
The v2 adapter SHALL implement the read-only mode (`PermissionPolicy("read_only")`, the delegate's: L4-DLG-015,
L4-DLG-016), and a `cli_major: 2` profile in `roles.delegate` SHALL load like any other delegate profile. In that mode
its native configuration SHALL be the same for every model, a paid one and an `opencode/` free one alike (no `ask`, no
sentinel): `permissions` exactly `[{*,*,deny}, {read,*,allow}, {read,*.env,deny}, {read,*.env.*,deny}, {glob,*,allow},
{grep,*,allow}, {external_directory,*,deny}, {external_directory,<private dir>/**,allow}, {external_directory,<private
dir>/*,allow}]` in that order (each rule `{action, resource, effect}`; the last matching rule wins, so the refuse-all
comes first), the top-level key `"lsp": false`, and `agents.build.steps` fixed at 25 (the recorded maximum of 69
finished read-only runs was 15, median 2, p90 6 [V, 2.2.6]). There SHALL be no allow for `shell`, `edit`, `write`,
`patch`, `webfetch`, `websearch`, `question`, `skill`, `subagent`, `todo`, `schedule` or `artifact`, and `options.tools`
and `options.steps` SHALL be ignored in this mode (a tools list can only widen it). v2's permission actions are
free-form strings that an unknown name leaves silently accepted, so the exact strings above are pinned by a test against
the configuration the live probe ran. The configuration of an implement or judge call and the hello SHALL NOT change,
and carries no `lsp` key; `options.max_output_tokens` adds its `providers` block (L4-OCV-020) in this mode too. A
read-only run that reaches 25 steps SHALL NOT be `ok`, whatever the export says (L4-OCV-006): its status is `error`
(`permission_blocked` when a call was refused) and its detail starts with `step_bound:`; the delegate takes it as it
takes any adapter error, so the question is asked again after 300 seconds and escalates with `delegate attempts used
(<n>)` at `delegate.max_attempts_per_question` (L4-DLG-013). The `read` denials of `*.env` and `*.env.*` do not stop
`grep` or `glob`, whose permission resource is the search pattern and not the path [V, 2.2.6]: the checkout of a v2
delegate has no such file (L4-DLG-030). A `cli_major: 2` profile in the other roles SHALL be unaffected.

#### Scenario: SCN-OCV-27 (+) A v2 profile in roles.delegate loads, and the adapter serves a read-only request
- **GIVEN** `roles.delegate: [oc2]` where `oc2` is an `opencode` profile with `options.cli_major: 2`, and the same
  profile in `roles.judges`
- **WHEN** the configuration loads, and separately when the v2 adapter is given a read-only request
- **THEN** the load succeeds with `roles.delegate == ["oc2"]`; the adapter builds the v2 `run --standalone` argv with no
  `--dir` and raises no `AdapterError`; a `cli_major: 1` delegate and a v2 profile in the other roles load as before

#### Scenario: SCN-OCV-53 (+) The read-only configuration is the probed allow-list, for a paid and a free model
- **GIVEN** a v2 profile on a paid model and one on an `opencode/` model, each with `options.tools` and `options.steps` set
- **WHEN** each read-only configuration is rendered
- **THEN** `permissions` and `lsp` equal the probe's fixture exactly, the two are equal to each other,
  `agents.build.steps` is 25, and nothing outside `read`, `glob` and `grep` is allowed

#### Scenario: SCN-OCV-54 (−) The other modes do not change
- **GIVEN** the implement and judge configurations of a paid and a free v2 profile
- **WHEN** they are rendered before and after this change
- **THEN** they are byte-identical and hold no `lsp` key

#### Scenario: SCN-OCV-55 (−) A read-only run that reaches 25 steps is not ok, and the question is asked again
- **GIVEN** a read-only run of 25 `step_start` events whose export says `succeeded`
- **WHEN** the adapter parses it and the delegate pass reads the result
- **THEN** the status is `error` with a detail that starts with `step_bound:`, the pass defers the question, and it
  escalates with `delegate attempts used (<n>)` at the attempts limit

### Requirement: L4-OCV-021 A v2 read-only run starts in the masked checkout, and its reply is the last message.
The v2 adapter's read-only `run` SHALL start `opencode2 run --standalone --format json -m <provider/model> --title "l4
delegate <stem>"` with the prompt on stdin and then EOF, with the request's `cwd` as the process's working directory
(the delegate's detached, masked worktree: v2 has no `--dir`), and SHALL NOT create or read a result file. The
environment SHALL be the request's (for the delegate, the harness's agent environment, which holds no forge or CI token:
`GITHUB_TOKEN`, `CI_JOB_TOKEN` and `L4_FORGE_TOKEN` are never in it) with the isolation of every v2 call on top (an
empty `XDG_CONFIG_HOME`, the call's own empty `XDG_STATE_HOME`, the five disable switches, the read-only
`OPENCODE_CONFIG_CONTENT`, and `XDG_DATA_HOME` as L4-OCV-017 says); the configuration has no `mcp`, so there is no tool
server. `session export` follows as for any run. The reply SHALL be the last top-level JSON object of the text after the
run's last tool call, else of the whole reply text, validated as a judge's reply (L4-DLG-015). The run SHALL fail the
reply, with no `structured`, status `error` and a detail that names the tools (`opencode2 called a tool outside the read
set (<names>)`), when any tool call completed that is not `read`, `glob` or `grep`, a `skill` call included (v2 offers
`skill` under a deny, and a call to it ends in an error such as `Unable to load skill <name>`, which is not one of the
exemptions below). A call refused before it ran (an error `Permission denied: <action>` or `... cannot ask the user for
permission`) and a call to a tool the request did not offer (an error `No tool named "<name>" is currently available`)
did nothing and SHALL count as neither: a run that goes on and finishes yields a reply when, and only when, the reply is
valid, and a run that ended with refused calls and no valid reply SHALL yield none and say so. The scan that implement
and judge runs share SHALL NOT change what it records as `permission_denials` or as a status.

#### Scenario: SCN-OCV-56 (+) The read-only run starts in the masked checkout, isolated, with no token
- **GIVEN** a delegate request for a v2 profile whose environment is the agent environment of a host with
  `GITHUB_TOKEN`, `CI_JOB_TOKEN` and `L4_FORGE_TOKEN` set, and a recording process runner
- **WHEN** the adapter runs it
- **THEN** the cwd is the request's `cwd`, the argv has no `--dir`, the environment holds the read-only configuration and
  the isolation of every v2 call and none of the three names, and no result file is created or read

#### Scenario: SCN-OCV-57 (−) A completed tool call outside the read set fails the reply, a skill call included
- **GIVEN** read-only runs with a completed `shell`, `write`, `edit` or `skill` call, each followed by a valid reply
- **WHEN** each is parsed
- **THEN** none has a reply, the status is `error` and the detail names the tools

#### Scenario: SCN-OCV-58 (+) A refused call and an unknown tool do not fail the reply
- **GIVEN** a read-only run with a denied `read` of `.env`, a `shell` refused for want of someone to ask, and a call to
  an unoffered tool (`No tool named`), then a valid reply
- **WHEN** it is parsed
- **THEN** it is `ok` with the reply, and `permission_denials` holds the two refused calls only
