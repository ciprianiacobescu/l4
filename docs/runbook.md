# L4 operations runbook

This runbook tells you how to operate the units of the L4 harness. It shows the states of a unit, how to find why a
unit stopped, and the procedures that make a unit move again.

It applies to harness 0.4.63 on GitHub and on GitLab. The text follows the rules of ASD-STE100 (Simplified
Technical English): short sentences, one instruction in each step, and each warning before its step.

Other documents:
- [quickstart.md](quickstart.md) tells you how to adopt the harness.
- [feedback.md](feedback.md) tells you how to ask for changes to the code of a unit.
- [state-diagram.md](state-diagram.md) shows all the phase transitions.
- [control-loop.md](control-loop.md) explains why you run `l4 retry` on the base branch, and how the unit branch runs again.

## Contents

1. [Read this first](#1-read-this-first)
2. [My unit does not move: where to start](#2-my-unit-does-not-move-where-to-start)
3. [The states of a unit](#3-the-states-of-a-unit)
4. [Find the state and the cause](#4-find-the-state-and-the-cause)
5. [Prepare your computer for l4 commands](#5-prepare-your-computer-for-l4-commands)
6. [Start a run](#6-start-a-run)
7. [Procedures for each state](#7-procedures-for-each-state)
8. [How to retry something](#8-how-to-retry-something)
9. [What your push does](#9-what-your-push-does)
10. [Reference](#10-reference)
11. [Known limits of 0.4.63](#11-known-limits-of-0463)
12. [Delivery plans](#12-delivery-plans)
13. [Reading the history (`l4 kg`)](#13-reading-the-history-l4-kg)
14. [Changes from a shared OpenSpec store (`l4 store`)](#14-changes-from-a-shared-openspec-store-l4-store)

## Words used in this runbook

| Word | Meaning |
|---|---|
| unit | One spec change: an OpenSpec change or a Kiro spec. |
| `<unit>` | The unit id: `openspec:<name>` or `kiro:<name>`. |
| `<name>` | The name of the spec folder of the unit. |
| unit folder | `openspec/changes/<name>/` (OpenSpec) or `.kiro/specs/<name>/` (Kiro). |
| `<branch>` | The unit branch: `l4/openspec/<name>` or `l4/kiro/<name>`. |
| `<base>` | The base branch (`forge.base_branch` in `.l4/config.yaml`, default `main`). |
| PR | A GitHub pull request or a GitLab merge request. Each unit has one PR. |
| note | The one comment that the harness keeps on the PR and changes at each step. |
| member | A person with write access (GitHub) or Developer access or higher (GitLab). |
| token | The forge token. The variable that `forge.token_env` names holds it: `L4_FORGE_TOKEN` by default, `GITHUB_TOKEN` in the setup-action form. |
| run | One CI job of the harness, or one `l4 run` command. |
| retry | Continue a unit from the place where it stopped: `l4 retry` or the label `l4:retry`. |
| restart | Start a unit again on a new branch: `l4 restart` or the label `l4:restart`. |
| operator label | The label `l4:retry`, `l4:resume` or `l4:restart` on the PR of a unit. |

## 1. Read this first

> **CAUTION: A green job does not mean that the unit moves.** On GitHub, exit 10, 11, 12 and 13 give a green job. Exit
> 10 (progress) gives a notice. Exit 11, 12 and 13 (a stop) give a yellow warning. On GitLab, the job shows
> `failed (allowed)`. Read the annotation or the note.

> **NOTE: The `l4 status` table shows why a unit stopped.** The column `REASON` has the cause, cut at 60 characters.
> `l4 status --unit <unit>` shows the full cause and the next command (section 4).

> **CAUTION: The operator labels and `l4 resume` do not start a run.** `l4 retry` and `l4 restart` start a run when the forge token is set, unless
> you add `--no-run` (without the token they print how to start one). After you add a label, start a run (section 6) or wait for the schedule.

> **CAUTION: Do not use `l4 run --unit` to retry a unit or to look at a unit.** On a halted or escalated unit it exits
> 13 and changes nothing. On other phases it runs agents from your computer. To continue a stopped unit, use
> `l4 retry`. To see what a run would do, use `l4 run --dry-run` ([10.4](#104-commands-for-operation)).

> **CAUTION: Do not edit the ledger (the `.l4/` folders) or `verification.md`.** The harness owns these files. A
> changed ledger can make the unit `corrupt`, or change its state with no error. The harness stops all work on a
> `corrupt` unit.

> **CAUTION: Do not increase `verifier.max_fix_rounds` or `feedback.max_rounds` to free one unit.** These values
> apply to all units. Use `l4 retry` or the label `l4:retry` (section 7.3). They add the rounds for one unit.

> **CAUTION: Do not write the text `L4-Run:` in a commit message.** The harness marks its own commits with it. When the
> newest commit of a push to a branch other than `<base>` has it, CI does not start.

> **CAUTION: Do not use the agent CLIs by hand on a runner for unit work.** Run a login step on a runner only when the
> note gives it. Do not copy a login to another computer: a copied login can make the original login stop.

The harness never merges a PR. A person merges it. The one exception is a unit in an active delivery plan with
`merge: auto` ([section 12](#12-delivery-plans)).

## 2. My unit does not move: where to start

Find what you see in the first column. Then go to the procedure.

On GitHub, a red job shows process exit 1 for each code except 10, 11, 12 and 13. Read the real code in the annotation
`l4 exit <n> (<name>): …`. On GitLab, read the line `l4 exit <n>`.

| What you see | Probable state | Procedure |
|---|---|---|
| `l4 status` shows the phase `halted` | `halted` | [7.2](#72-halted) |
| `l4 status` shows the phase `escalated` | `escalated` | [7.3](#73-escalated) |
| The note starts with `### Halted:` | `halted` | [7.2](#72-halted) |
| The note starts with `### Escalated:` | `escalated` | [7.3](#73-escalated) |
| The note starts with `### Abandoned:` | `abandoned` | [7.13](#713-a-pr-closed-without-a-merge-or-a-deleted-unit-branch) |
| The note has `### Waiting for you: a human answer`, or the PR has the label `l4:needs-answers` | `awaiting_human`, or `fixing` when the heading ends with `(fix unit …)` | [7.1](#71-awaiting_human-a-question-waits-for-you) |
| The note has `### Waiting for capacity` | `waiting_capacity` | [7.4](#74-waiting_capacity-no-agent-is-available) |
| The note has `### Base merge needed`, and each run exits 1 | `verifying`, with a merge conflict | [7.7](#77-base-merge-conflict) |
| The note has `### Re-verifying after the hand-off` | `verifying` or `implementing` again (the note says which) | [7.5](#75-in_review-the-pr-is-ready) |
| The note has ``### The `l4:resume` label was not honoured`` | `halted`, `escalated`, `waiting_capacity` or `abandoned` | [7.2](#72-halted), step 8 of the label procedure |
| The note has `### The Kiro done-gate did not pass after the merge` | `merged` | [7.6](#76-after-the-merge) |
| The PR is ready for review and has the label `l4:in_review` | `in_review` | [7.5](#75-in_review-the-pr-is-ready) |
| The PR is closed with no merge, or the unit branch is deleted | `abandoned`, or the phase before the deletion | [7.13](#713-a-pr-closed-without-a-merge-or-a-deleted-unit-branch) |
| You want to change the spec of a unit that has a branch | any phase that is not finished | [7.14](#714-change-the-spec-of-a-unit-that-has-a-branch) |
| The job is red with exit 14 (the unit usually has no PR yet) | rejected | [7.8](#78-rejected-unit-exit-14) |
| `l4 status` shows the phase `corrupt` | corrupt ledger | [7.9](#79-corrupt-ledger) |
| The log has `is locked by another run: skipped` | locked | [7.11](#711-locked-unit) |
| The job is red with exit 1, 2 or 3 | error | [7.12](#712-red-job-exit-1-2-or-3) |
| The job is red with exit 16 | cancelled run | [7.10](#710-cancelled-or-timed-out-run-exit-16) |
| The log says `nothing to do: no unit has a next step`, but you expect work | — | [Section 4](#4-find-the-state-and-the-cause), then [section 9](#9-what-your-push-does) |
| No run started after your push | — | [Section 9](#9-what-your-push-does) |
| The job runs, and its log has no new line for a long time | a working run, or a stuck one | [4.6](#46-is-the-job-stuck) |

Each stuck unit has one command and one label. Use the command from your computer. Use the label on the PR. A label
needs a member who is not the user of the forge token.

| The unit is | Command | Label |
|---|---|---|
| `halted` | `l4 retry --unit <unit> --reason "<why>"` | `l4:retry` |
| `escalated` | `l4 retry --unit <unit> --reason "<why>"` (at a round limit it adds a round) | `l4:retry` |
| `waiting_capacity`, and you want it to continue now | `l4 retry --unit <unit> --reason "<why>"` | `l4:retry` |
| `in_review`, and you want a new verification | `l4 retry --unit <unit> --reason "<why>"` | None. Use the command. |
| `merged`, and the archive or the done-gate failed | `l4 retry --unit <unit> --reason "<why>"` | None. Use the command. |
| `abandoned` (the PR was closed with no merge) | `l4 restart --unit <unit> --reason "<why>"` | `l4:restart` |
| Any started unit that you want to start again | `l4 restart --unit <unit> --reason "<why>"` | `l4:restart` |

The label `l4:resume` means `l4:retry`. The command `l4 resume` does the same as `l4 retry` for a halted or an
escalated unit. It starts no run.

## 3. The states of a unit

The state of a unit is its phase. The harness writes each phase change as an event in the ledger of the unit. The PR of
the unit has the label `l4:<phase>`.

```mermaid
stateDiagram-v2
  [*] --> intake
  [*] --> implemented: all tasks are done at the start
  intake --> ready
  ready --> implementing
  implementing --> clarifying: agent question
  clarifying --> implementing
  implementing --> awaiting_human: question for a person
  clarifying --> awaiting_human
  awaiting_human --> implementing: answers pushed
  implementing --> implemented: all tasks done
  implemented --> verifying
  verifying --> fixing: FAIL, fix unit
  fixing --> verifying
  verifying --> awaiting_human: NEEDS_HUMAN
  awaiting_human --> verifying: verdicts answered
  verifying --> verified: PASS
  verified --> fixing: minor findings
  verified --> in_review: hand-off
  in_review --> verifying: your commit, red CI or retry
  in_review --> implementing: answers, spec edit or feedback
  in_review --> merged: a person merges
  implementing --> halted: breaker
  fixing --> halted: breaker
  verifying --> escalated: cannot fix alone
  halted --> implementing: retry (or to fixing)
  escalated --> verifying: retry
  in_review --> abandoned: PR closed with no merge
  abandoned --> [*]: restart starts a new branch
  merged --> [*]
```

`waiting_capacity` is not in the diagram. A unit can go there from `ready`, `implementing`, `implemented`, `verifying`
or `fixing`. It returns to the same phase. A PR closed with no merge makes every phase except `merged` `abandoned`. The
diagram shows only `in_review`. A push that changes the spec ([7.14](#714-change-the-spec-of-a-unit-that-has-a-branch))
sends many phases to `implementing`. The diagram does not show it. [state-diagram.md](state-diagram.md) has all the
transitions.

| Phase | What it means | Who acts next | Exit code | Procedure |
|---|---|---|---|---|
| `intake` | The harness examines the spec. | Harness | — | — |
| `ready` | The spec is correct. The unit waits for a lease. | Harness | — | — |
| `implementing` | Agents do the tasks test-first: a red step (a test that fails), then a green step (the code). | Harness | — | — |
| `clarifying` | The clarifier agent answers the questions of the implementer agent. | Harness | — | — |
| `awaiting_human` | A question waits for a person. | **Person** | 11 | [7.1](#71-awaiting_human-a-question-waits-for-you) |
| `implemented` | All tasks are done. Verification did not start. | Harness | — | — |
| `verifying` | The verifier examines the full branch: gates, tests and a judge agent. | Harness | — | — |
| `fixing` | A fix unit repairs the findings of a failed verification. | Harness, or a **person** for a fix-unit question | — (11 when a fix-unit question waits) | [7.1](#71-awaiting_human-a-question-waits-for-you) |
| `verified` | Verification passed. The hand-off is next, or a fix unit for minor findings. | Harness | — | — |
| `in_review` | The PR is ready for review. | **Person** | 0 | [7.5](#75-in_review-the-pr-is-ready) |
| `merged` | A person merged the PR. | Harness | 0 | [7.6](#76-after-the-merge) |
| `waiting_capacity` | No agent of a necessary role is available. | Harness, sometimes a **person** | 12 | [7.4](#74-waiting_capacity-no-agent-is-available) |
| `halted` | A breaker stopped the unit. | **Person** | 13 | [7.2](#72-halted) |
| `escalated` | Verification failed, and the harness cannot continue alone. | **Person** | 13 | [7.3](#73-escalated) |
| `abandoned` | A person closed the PR with no merge. | **Person** | — | [7.13](#713-a-pr-closed-without-a-merge-or-a-deleted-unit-branch) |

A fix unit is a small unit that the harness writes when verification fails. Its folder is next to the unit folder, with
the name `<name>-fix-<n>`, on the same branch. You never run a fix unit. The harness runs it as part of its parent.

## 4. Find the state and the cause

The harness records the cause of each stop. The cause has a short code (`reason`) and a text (`detail`). Examine these
places in this sequence.

| Place | What it shows |
|---|---|
| 1. `l4 status` (column `REASON`) | The `detail` of a halted or escalated unit, cut at 60 characters. For other phases: the open question ids, or `until <time>`. |
| 2. `l4 status --unit <unit>` | `Cause:` (the full `detail`), `Stopped in run:` (the run id), `Or:` (the label) and `Next:` (the command). |
| 3. The note on the PR | The heading `### Halted: <detail>` or `### Escalated: <detail>`, and what to do. |
| 4. `l4 plan` (column `REASON`) | `halted: <detail>` or `escalated: <detail>`. |
| 5. The CI log of the run that stopped the unit | The line `[l4] run: <unit> halted: <detail>` or `[l4] run: <unit> escalated: <detail>`. |
| 6. `l4 status --unit <unit> --json` | `halt_reason` (the code), `halt_detail` (the text), `reason` and `next`. |
| 7. `outcome.json` of that run | `exit_reason` of the unit. |
| 8. `verification.md` on the branch, section `## Fix unit` | The round that failed. Only for an escalation by verification. |
| 9. The ledger | The `phase.changed` event, with `reason` and `detail`. |

> **NOTE:** A unit that stopped before harness 0.3.0 has no `detail` in its ledger. The `REASON` column then shows the
> old text, and `halt_reason` can be empty. The note can say "no fix round is left" also when rounds are left. Use
> `l4 retry`, and read `verification.md` for the cause.

> **NOTE:** After a refused label, the heading of the note shows the short code of the cause (for example
> `fix_rounds_exhausted`), not the text. Read `Cause:` in `l4 status --unit <unit>`.

The codes of `halt_reason` are:

| State | Codes |
|---|---|
| `halted` | `max_task_attempts`, `unselectable_task`, `baseline_failed`, `secret_in_push`, `planted_link`, `fix_records` |
| `escalated` | `fix_rounds_exhausted`, `no_convertible_finding`, `no_fix_units`, `fix_unit_not_created`, `feedback_rounds_exhausted`, `same_failure`, `verifier_errors`, `ci_not_fixed` |

### 4.1 Read the note on the PR

> **NOTE:** The note is not a permanent record. A retry replaces the text with `Nothing is waiting for a human
> answer.` A retry also clears `halt_reason` and `halt_detail`. After a retry, only the CI log of the run that stopped
> the unit (4.2), its GitLab artifact (4.3) and the ledger (4.5) keep the cause.

1. Open the PR of the unit. Its source branch is `<branch>`.
2. Find the comment of the harness. It starts with a heading of level 3 (`###`).
3. Read the heading.
4. Find the heading in [section 2](#2-my-unit-does-not-move-where-to-start) or in [10.3](#103-headings-of-the-note).
5. Go to the procedure.

If the comment is only `Nothing is waiting for a human answer.`, use 4.2 to 4.5.

### 4.2 Read the CI log of the run that stopped the unit

> **CAUTION:** Only the run that stopped the unit has the reason line. Later runs do not work on halted or escalated
> units. They show the unit only in the tables of `l4 plan` and `l4 status`. Examine older runs until you find the
> line `phase … → halted` or `phase … → escalated`.

**On GitHub:**

1. Open the **Actions** tab.
2. Select the workflow `l4`.
3. Find the run that stopped the unit. Its summary page shows a yellow annotation, for example
   `l4 exit 13 (halted): halted: task 1.1: max_task_attempts (3) reached in red; last failure: …`.
4. Read the annotation. It gives the exit code and the reason.
5. Open the job log.
6. Search for `[l4] run:` and for the unit id.

With the GitHub CLI:

```sh
gh run list --workflow l4.yml --limit 20
gh run view <run-id> --log | grep -F '[l4]'
```

**On GitLab:**

1. Open **Build > Pipelines**.
2. Find the pipeline of the run.
3. Open the job `l4`. A designed stop shows as `failed (allowed)`.
4. Find the line `designed stop, not a failure: l4 exit <code> (<name>): <reason>`.
5. Search the log for `[l4] run:` and for the unit id.

To follow a pipeline from a terminal, use
`l4 ci watch --project <group/name> --ref <base> --tail 60` (GitLab) or `l4 ci watch --repo <owner/name>` (GitHub).
Put a token in `GITLAB_TOKEN` (GitLab) or `GH_TOKEN` (GitHub), or add `--auth-env <variable>`. Without a token, the
command stops with exit 2. The option `--ref <base>` does not follow a pipeline that a push to a unit branch started.
A designed stop is a success for `l4 ci watch`.

The important log lines:

| Line | What it tells you |
|---|---|
| `[l4] run: <unit> halted: <detail>` | Why the unit halted. This is the full text. |
| `[l4] run: <unit> escalated: <detail>` | Why the unit escalated. This is the full text. |
| `[l4] <unit> phase <from> → <to> (<trigger>)` | A phase change. |
| `[l4] <unit> task <k> <red\|green> attempt <n> failed: <reason>` | Why one attempt failed. The phase can also be `single`. For a fix unit, `[<fix unit>]` follows the unit id. The reason is cut. The full text is on the line `[l4] implementer: <k>: <phase> attempt <n> failed: …`. |
| `[l4] <unit> halted: <code> (task <k>)` | The short code of the breaker. |
| `[l4] <unit> task <k> <phase> attempt <n>: L4 repaired the result (<fix>; <fix>)` | The result object of the agent broke the result contract, for example a missing `summary`, a `status` that names the phase, or a text that is too long. The harness repaired it with fixed rules (`result.normalized`), and the gates and the verifier still judge the work. Each `<fix>` is `<field> <fix>` with its details, for example `status set to done, was red`, `summary set from final_message` or `notes_for_verifier cut from 2417 characters`. The attempt did not fail for the result. |
| `[l4] <unit> agent <phase> task <k> <status> (<time>, <model>), context peak <n>k tokens` | The end of an agent step. The last part is the largest context that the agent used in one call: `<n>k tokens` for OpenCode and Claude Code, `<p>%` for Kiro. Codex and a command give none, and an older ledger has none. |
| `[l4] <unit> task <k> <phase> attempt <n> failed on <profile>: <reason>` | The same as the attempt line above, with the profile that ran the attempt. Older ledgers have no profile. |
| `[l4] <unit> task <k> <phase>: escalated from <from> to <to> after <n> failed attempts` | The step moved to the next profile of `roles.implementer` (`implementer.escalated`). |
| `[l4] <unit> task <k> <phase>: <from> failed <n> attempts; no later profile can take it (<reason>); it stays on <from>` | A warning. No later profile could take the step, so it stays on its profile (`implementer.escalation_skipped`). |
| `[l4] <unit> task <k> <phase>: <from> failed <n> attempts; no later profile can take it (<reason>); it starts on <on>` | A warning. A run that continues a step that an earlier run moved from `<from>` could not make that move again (for example the profile it went to is cooling), so the step starts on the run's own profile `<on>` (`implementer.escalation_skipped` with `on`). |
| `[l4] <unit> implementer: <profile> ok (…) → selected, escalated from <from>` | The selection of the new profile after an escalation. |
| `[l4] <unit> halted: max_task_attempts (task <k>: <p1> <f1>, <p2> <f2>)` | The halt, with the failed attempts of each profile. |
| `[l4] <unit> task <k> <phase>: the prompt holds the person's retry note of <ts>` | The prompt of the step carries the `--reason` of your `l4 retry` (`prompt.rendered`). |
| `[l4] <unit> verdict <PASS\|FAIL\|NEEDS_HUMAN> (round <n>, …)` | The result of a verification round. |
| `[l4] <unit> agent <phase> step started (task <k>, attempt <n>, <agent>)` | An agent step starts. This line is at INFO since 0.4.5. |
| `[l4] <unit> task <k> <phase> attempt <n>: <profile> working <elapsed>, <c> tool calls, last activity <t> ago` | The heartbeat line. It shows that the agent step goes on. L4 writes it every `implementer.heartbeat` (default 2 minutes). While a tool call is open, the line ends with `, <m> tool call(s) open for <t>`. A `command` step gives no count: the line is `working <elapsed>`. Read [4.6](#46-is-the-job-stuck). |
| `[l4] <unit> task <k> <phase> attempt <n>: no activity from <profile> for <t>; L4 stopped it (implementer.idle_timeout)` | A warning. The agent printed nothing for `implementer.idle_timeout` and had no open tool call, so L4 stopped it (`agent.idle`). The attempt failed, unless the line ends with `; ... it is a limit of the profile, not a failed attempt` (a stall limit, below). |
| `[l4] <unit> task <k> <phase> attempt <n>: no activity from <profile> for <t>; L4 stopped it (implementer.idle_timeout); no tool call was made, so it is a limit of the profile, not a failed attempt` | A warning, from 0.4.42. The agent did nothing for the whole idle time, with another profile in `roles.implementer`. The profile cools for `availability.default_cooldown`, its cached hello is cleared, the task goes on on the next usable profile, and nothing counts as a failed attempt (`agent.idle{silent: true}`). A second one for the same task ends with `; silent: already once for this task, so it counts as a failed attempt`. |
| `[l4] <unit> task <k> <phase> attempt <n>: no activity from <profile> for <t>; L4 stopped it (implementer.idle_timeout); <c> tool calls were made; it is a limit of the profile, not a failed attempt` | A warning. The agent made tool calls and then printed nothing for `implementer.idle_timeout`, and a later profile in `roles.implementer` can take the step. The step's uncommitted work is discarded (`agent.idle` has `discarded_files`), the profile cools for `availability.default_cooldown` (`availability.cooldown` of kind `idle`), its cached hello is cleared, the task goes on on the next usable profile, and nothing counts as a failed attempt (`agent.idle{kind: idle, as_limit: true}`). The line ends with `; <reason>, so it counts as a failed attempt` when it is the task's second stall (`idle: already once for this task`) or no other profile can take the step (`idle: no other profile can take the step`). |
| `[l4] <unit> task <k> <phase> attempt <n>: <profile> reached the time limit (30m); it is a limit of the profile, not a failed attempt` | A warning. The agent step reached the 30 minute limit, and a later profile can take the step. The same as the line above, with `agent.time_limit{as_limit: true}` and a cool-down of kind `time`. The line ends with `; <reason>, so it counts as a failed attempt` for the same two reasons (`time: already once for this task`, `time: no other profile can take the step`), and has no suffix with one profile in `roles.implementer`. |
| `[l4] <unit> task <k> <phase> attempt <n>: no activity from <profile> for <t>; L4 stopped it (implementer.idle_timeout, raised to <limit> for the longest gate run)` | A warning, from 0.4.58. The same stop as the line above, for an OpenCode or `command` step. The idle limit of such a step is raised to 1.5 times the longest gate run of this unit run plus 60 seconds, at most the step's 30 minutes, because the stream of OpenCode shows no open tool call, so `<t>` is the raised limit and not `implementer.idle_timeout`. `agent.idle` has `limit_s` and `raised_by`. The attempt's reason reads `the agent showed no activity for <limit> (implementer.idle_timeout <t0>, raised to the longest gate run of this run plus a margin, because <adapter> shows no open tool call), so L4 stopped it`. |
| `[l4] <unit> gate baseline reused (the green run of <sha>)` | An INFO line from 0.4.42. The task's baseline is the report of the previous task's green test gate, because the code is the same, so the test gate did not run again (`gate.reused`). |
| `red: <n> new tests fail, as intended` (one: `red: 1 new test fails, as intended`) | The red gate is as it must be: only new tests fail, and they fail by an assertion. The raw gate line is now at DEBUG. For another red result, the raw gate line stays at INFO. |
| `[l4] run: <unit>: waiting_capacity, retry_after <time>: <why>` | No agent is available, and when the harness tries again. With no recorded time, the line is `[l4] run: <why>`. |
| `[l4] run: <unit> rejected: <reasons>` | The spec is not correct (exit 14). |
| `[l4] run: <unit>: internal error: <Type>: <message>` | One unit stopped with an error. The other units go on. |
| `[l4] sweeper: <unit>: …` | Merges, archives, CI results, closed PRs and the operator labels. |
| `[l4] retry: <unit> retried: now <phase>` | The result of `l4 retry`. |
| `[l4] sweeper: <unit>: retried by a member's l4:retry label (event <n>)` | The sweep acted on the label `l4:retry` or `l4:resume`. |
| `[l4] sweeper: <unit>: started over by a member's l4:restart label (event <n>): attempt <n>` | The sweep restarted the unit. |
| `[l4] sweeper: <unit>: MR !<n> was closed without a merge: abandoned; l4 restart starts the unit over` | The PR was closed. The unit is `abandoned`. |
| `[l4] run: nothing to do: no unit has a next step` | No unit needs the harness. |
| `[l4] cli: internal error: <type>: <message>` | The command stopped with an error (exit 1). |

> **NOTE:** When `ci.upload_artifacts` is `false`, a run keeps no gate log. The committed ledger then holds the
> evidence: `gate.finished` of a failing test gate with no report, no executed test or a collection error, and
> `task.attempt_failed`, carry an `excerpt` of at most 600 characters (the `E` lines and the deepest repository
> location, redacted). Read it with `l4 status --unit <unit> --events --type gate.finished`.

### 4.3 Read the run artifact

On GitLab, each run keeps the folder `.l4-out/` as a job artifact for 1 week. On GitHub, each run keeps it as the
artifact `l4-out` for 7 days, when `ci.upload_artifacts` is `true` (the default). When it is `false`, the run says so
in the last log line: `artefacts: …/ (not uploaded: ci.upload_artifacts is false; the ledger's gate.finished and
task.attempt_failed events carry the excerpts)`.

> **NOTE:** The GitHub workflow of harness 0.2.0 uploads no artifact, because its upload step skips the hidden folder.
> Run `l4 upgrade` with harness 0.2.1 or later to correct the workflow. Until then, use the annotation and the job log
> (4.2).

> **NOTE:** `outcome.json` holds only the units of that run. A unit that halted in an earlier run is not in it. In CI,
> the step `plan --sweep` writes `outcome.json` first, and `run` replaces it. If `doctor` or `plan` stops the GitLab
> script, the file is the file of the plan (no `exit_reason`), or it is absent. The folder `logs/` can hold two files.
> The id of the run is `run_id` in `outcome.json`.

1. Download the artifact.
   - On GitHub: `gh run download <run-id> -n l4-out`, or the **Artifacts** list on the summary page of the run.
   - On GitLab: on the job page, select **Job artifacts > Download**.
2. Open `outcome.json`.
3. For each unit, read `phase_after` and `exit_reason`.
4. Open `l4.env`.
5. Read `L4_EXIT` and `L4_PHASES`.
6. For the full record, read `logs/<run-id>.jsonl`:

   ```sh
   # phase changes, breakers and the end of the run
   jq -c 'select(.stream=="event") | .event | select(.type=="phase.changed" or .type=="breaker.tripped" or .type=="run.finished") | {seq,type,from,to,trigger,reason}' logs/<run-id>.jsonl
   # warnings and errors
   jq -r 'select(.stream=="log" and (.level=="WARNING" or .level=="ERROR")) | "\(.level) \(.logger): \(.msg)"' logs/<run-id>.jsonl
   ```

7. For the work of an agent, read `agent/<run-id>/`. Each step has the prompt (`.prompt.md`), the event stream
   (`.jsonl`) and the error output (`.stderr`).
8. For the gates, read `gates/<run-id>/`. Each gate has one numbered log file.

### 4.4 Use `l4 status` and `l4 plan` on your computer

Do the steps of [section 5](#5-prepare-your-computer-for-l4-commands) first.

> **NOTE:** From 0.4.45, `l4 status`, `l4 plan`, `l4 resume`, `l4 run` (also `--unit` and `--dry-run`) and `l4 archive`
> fetch the unit branches, the lock refs and the plan refs from `origin` themselves, before they read anything. Before
> 0.4.45 they read only your local copies of the remote branches outside CI, and the result was old or empty if you had
> not fetched. The fetch uses the token that `forge.token_env` names when the variable is set, and your own git
> credentials (a credential helper or an ssh key) when it is not. Step 1 is no longer needed for these commands.

> **NOTE:** `--no-fetch` (on the same five commands) fetches nothing for the state and reads your local copies, as
> before 0.4.45. Use it offline, or to look at the refs as your last fetch left them. A CI job cannot use it (exit 2). It
> does not reach the worktree of `l4 run`, `l4 resume` and `l4 archive`: that worktree fetches the base branch and the
> unit branch before the harness cuts the branch it works on, so these three still need the forge.

> **NOTE:** When the fetch fails on your computer, `l4 status` prints one warning, `could not refresh from the forge
> (<reason>); showing local refs`, and shows the local refs (it gives up on the fetch after 15 seconds). The other
> commands stop before they read anything with `could not refresh from the forge (<reason>)` and exit 1, or exit 3 when
> the forge refused your credential. The message ends with the way on: for `l4 plan` and `l4 run --dry-run`, `pass
> --no-fetch to read the local refs`; for `l4 run`, `l4 resume` and `l4 archive`, that the command needs the forge and
> that `l4 status --no-fetch` reads the local state. When the credential was refused and the variable of `forge.token_env`
> is set, the message says that git uses it instead of your credential helper: check or unset it.

> **NOTE:** If `forge.branch_prefix` is not `l4/`, use your prefix in the first refspec of the fetch command.

1. Optional (the commands of this section fetch by themselves from 0.4.45; do it to read the refs with `git`, or to
   fetch by hand before a `--no-fetch` command). Fetch the unit branches and the lock refs:

   ```sh
   git fetch --prune origin '+refs/heads/l4/*:refs/remotes/origin/l4/*' '+refs/l4/locks/*:refs/l4/locks/*'
   ```

2. Show all units:

   ```sh
   l4 status
   ```

   | Column | Meaning |
   |---|---|
   | `PHASE` | The phase. `corrupt` means that the ledger cannot be read. `-` means that no run started the unit. |
   | `REASON` | The cause of a stop, cut at 60 characters (`halted`, `escalated`). The open question ids (`awaiting_human`). `until <time>` (`waiting_capacity`). `-` for other phases. |
   | `ITER` | The number of harness invocations that wrote to the ledger of the unit. |
   | `TASKS` | Done and total required tasks of `tasks.md`. |
   | `OPEN-Q` | The ids of open questions. |
   | `VERDICT` | The last verdict: `PASS`, `FAIL` or `NEEDS_HUMAN`. |
   | `LAST` | The time since the newest event in the ledger of the unit, for example `6m ago`. `-` means that the unit has no event. |
   | `SOURCE` | `branch`: from the unit branch. `worktree`: from your checkout (no branch found). `archive`: from an archived OpenSpec change that has `feedback.md`. |
   | `FEEDBACK` | The count of feedback items in each state. It shows only when a unit has feedback. |

3. Show one unit with the full cause and the next step:

   ```sh
   l4 status --unit <unit>
   ```

   The output has these lines, under the table:

   ```text
   Phase: halted
   Cause: task 1.1: max_task_attempts (3) reached in red; last failure: …
   Stopped in run: <run id>
   Or: add the label l4:retry
   Retry note: the --reason of l4 retry goes to the implementer of task 1.1
   Next: l4 retry --unit <unit> --reason TEXT
   ```

   Two more lines can follow `Stopped in run:`:

   ```text
   Last activity: 6m ago (agent.finished, task 2.1, run 24680)
   Open run: 24681 started 21m ago, no end recorded: https://github.com/<owner>/<repo>/actions/runs/24681
   ```

   `Last activity:` is the newest event in the ledger, with its type, its task and its run. `Open run:` shows the newest `l4 run` that started and has no end recorded.
   The link shows only when the ledger holds the CI link of the run (`run.started.ci_url`).

   `Cause:` and `Stopped in run:` show only while the unit is stopped. `Or:` shows only for a unit that a label
   moves. `Retry note:` shows only for a unit halted on `max_task_attempts` that names a task. `--json` then has
   `halt_task`. `Next:` is the bare command. For a unit that waits for an answer, it names the file and the question ids.

4. Show the full state of one unit:

   ```sh
   l4 status --unit <unit> --json
   ```

   | Field | Meaning |
   |---|---|
   | `halt_reason` | The code of the cause of the stop ([section 4](#4-find-the-state-and-the-cause)). It is empty after a retry. |
   | `halt_detail` | The text of the cause. It is empty after a retry. |
   | `reason` | The text that the column `REASON` shows, whole. |
   | `next` | The command or the action that moves the unit. |
   | `previous_phase` | The phase that a retry returns to. |
   | `retry_after` | When the harness tries the agents again (`waiting_capacity`). |
   | `fix_rounds_counted`, `fix_rounds_extra` | Fix rounds used, and rounds added by a retry or a resume. The limit is `verifier.max_fix_rounds` (default 3) plus `fix_rounds_extra`. |
   | `feedback_rounds_used`, `feedback_rounds_extra` | Feedback rounds used, and rounds added by a retry or a resume. The limit is `feedback.max_rounds` (default 5) plus `feedback_rounds_extra`. |
   | `refused_signals` | Operator labels that the harness did not accept, and why. |
   | `ci_failure` | The red jobs of your own CI on the hand-off commit. |
   | `last_activity` | The newest event: `ts`, `type`, `run_id`, and `task` when the event has one. `null` when the unit has no event. |
   | `open_run` | The run with no end recorded: `run_id`, `started`, and `ci_url` when the ledger holds it. `null` when no run is open. |

5. Show the next action of each unit:

   ```sh
   l4 plan
   ```

   The column `NEXT` is `implement`, `clarify`, `verify`, `hand_off`, `follow_up` or `none`. The value `none` means
   that the harness does nothing for this unit. The column `REASON` tells you why, and who must act. For a halted or
   escalated unit, it holds the recorded cause.

### 4.5 Read the ledger

Use the ledger only when the other places do not give the cause. Do not change it.

- **Before the hand-off**, the ledger is in `<unit folder>/.l4/ledger/<run-id>.jsonl` on `<branch>`, one file for each
  run:

  ```sh
  git show origin/<branch>:<unit folder>/.l4/ledger/
  git show origin/<branch>:<unit folder>/.l4/ledger/<run-id>.jsonl
  ```

- **After the hand-off**, new events go to the lock ref `refs/l4/locks/<framework>/<name>`, in the folder
  `ledger-pending/`:

  ```sh
  git show refs/l4/locks/<framework>/<name>:ledger-pending/
  ```

- **At all times**, the events of the sweep go to the lock ref. These are `resume.refused`, `resume.hint`, `ci.failed`,
  `pr.closed` and `archive.failed`.

A halt is a `breaker.tripped` event, then a `phase.changed` event with `"to": "halted"`. The event `phase.changed`
has the code in `reason` and the text in `detail`. `breaker.tripped` has a short code in `reason` (for example
`max_task_attempts`) and the details in `last_failure`, `detail` or `paths`.

The event `result.normalized{task, phase, attempt, source, fixes}` says that the harness repaired the result object of
an agent step. `source` is `result` or `final_message`. `fixes` lists `{field, fix, from?, to?, was?, count?, length?}`
and holds no text of the agent. The event `agent.finished` has `context_peak_tokens` or `context_peak_percent` when the
agent's stream shows the largest context of one call.

The event `agent.idle{task, phase, attempt, profile, silent_s, tool_calls?}` says that L4 stopped an agent that had no
activity for `implementer.idle_timeout`. It comes before `agent.finished` of the same step. From 0.4.42 it also has
`silent` (`true` when the agent made no tool call and another profile can take the task: a limit of the profile, not a
failed attempt) and, for the task's second stall, `reason`. `tool_calls` is left out when no stream reader counted (the `command` adapter). A stall of any kind has `kind` (`silent` or `idle`), `as_limit` (`true` when it was a limit and no attempt) and, for a limit, `discarded_files` and `discarded_paths` (at most 20): the files the step left uncommitted, which the move discarded. The 30 minute limit is the event `agent.time_limit{task, phase, attempt, profile, limit_s, tool_calls?, as_limit, reason?, discarded_files?, discarded_paths?}`, before `agent.finished`, and has no `agent.idle`. From 0.4.58 it also has `limit_s`, the idle limit
that applied in seconds, and, when the limit was raised above `implementer.idle_timeout` for an OpenCode or `command`
step (see [4.6](#46-is-the-job-stuck)), `raised_by{gate, seconds}`: the name and the whole seconds of the longest gate
run of the unit run that raised it. The event `gate.reused{name, from, task, source_sha,
tree}` says that a task's baseline took the report of the green test gate of `source_sha`. The event `run.started` has
the field `ci_url` (`run.started.ci_url`), the CI link of the run. The event `gate.finished` of a red gate has `red_new_failing` (the number of new tests
that fail by an assertion). The heartbeat line is not a ledger event.

### 4.6 Is the job stuck?

Use this procedure when the job runs and its log has no new line for a long time. A step of an agent can take many
minutes. A long step is not a fault. Look for signs of life first.

1. Read the log of the running job. While an agent step runs, L4 writes a heartbeat line every `implementer.heartbeat`
   (default 2 minutes):

   ```text
   [l4] <unit> task 2.1 green attempt 1: <profile> working 6m, 14 tool calls, last activity 20s ago
   [l4] <unit> task 2.1 green attempt 1: <profile> working 12m, 31 tool calls, last activity 40s ago, 1 tool call open for 4m
   ```

   The line has the form `working <elapsed>, <c> tool calls, last activity <t> ago`. When a tool call is open, it
   ends with `<m> tool call open for <t>` (or `<m> tool calls open for <t>`: the time of the oldest call).

   | What you see | What it means |
   |---|---|
   | The count of tool calls grows, and `last activity` is small | The agent works. Wait. |
   | `last activity` grows, and a tool call is open | A long command runs, for example a test run. Wait. |
   | `last activity` grows, and no tool call is open | The agent is silent. L4 stops it after `implementer.idle_timeout` (default 10 minutes). For OpenCode, from 0.4.58, the limit is raised to at least 1.5 times the longest gate run of the unit run plus 60 seconds. With another profile in `roles.implementer` that can take the step, the profile cools and the task moves on, once per task (below). |
   | No heartbeat line for more than 2 minutes | The step is not running. The job can wait for a gate, a judge or a push. Read the last lines of the log. |

2. Know the limits. L4 stops an agent step in two cases:

   - The agent prints nothing for `implementer.idle_timeout` (default 10 minutes) and has no open tool call. L4 sends
     SIGINT, waits 5 seconds, and then kills the process. The log has the warning `no activity from <profile> for <t>`.
     From 0.4.58, for an OpenCode step (and a `command` step), whose stream never shows an open tool call, the limit is
     raised to at least 1.5 times the longest test, lint or typecheck gate run of the unit run plus 60 seconds (at most
     the step's 30 minutes, and never below `implementer.idle_timeout`), so a gate that the agent runs itself does not
     read as silence. The warning then ends with `(implementer.idle_timeout, raised to <limit> for the longest gate
     run)`. Raise `implementer.idle_timeout` only when a step is idle for another reason, for example a long command
     that is not a gate.
   - One agent step takes more than 30 minutes. The failure reason is `the agent step reached its time limit (30m)`.

   Both stops are a *stall*. With one profile in `roles.implementer`, a stall fails the attempt, not the unit. With more
   than one, a stall is a limit of its profile and no failed attempt, once per task, when a profile that comes after it in
   the chain, is not cooling and is not spent for the task can take the step. This holds for an idle stop in which the agent made no tool call at
   all (a *silent stop*), for an idle stop after a tool call, and for the 30 minute limit. The profile is useless for
   now, so L4 discards the step's uncommitted work (a red commit stays), the profile cools for
   `availability.default_cooldown`, its cached hello is cleared, the task goes on on the next usable profile in a new
   session, the next task starts there too, and no attempt counts. The cool-down covers the profile's tool and model for
   every role, so a profile that is also the only judge or delegate is skipped there too for those 30 minutes. If the same task stalls a second time, on any
   profile and in any way, that stop counts as a failed attempt, so a chain whose profiles all stall halts on
   `max_task_attempts` and does not wait for ever. An idle stop after a tool call, or a 30 minute stop, with no profile
   after the stalled one that can take the step (every later profile is cooling or spent, or has the same adapter and
   model, or the stalled profile is the last of the chain: the move is forward only, so a stall never sends the task back to
   a weaker profile), and one in a fix
   task that already moved after a limit, fails the attempt as before and cools nothing. A silent stop keeps a rule of
   its own: it is a limit even then, and with no usable profile left the unit waits for capacity. After
   `implementer.escalate_after` failed
   attempts, the next profile of `roles.implementer` takes the phase. To change a limit, set `implementer.idle_timeout` or `implementer.heartbeat` in
   `.l4/config.yaml` (`0` turns the rule off; the minimums are `1m` and `30s`). The harness pin must be 0.4.5 or later
   before you edit the config, because the schema is strict.

   To see which profile stalls, count the `availability.cooldown` records of kind `silent`, `idle` and `time` per profile
   in the ledger, or the `agent.idle` and `agent.time_limit` records with `as_limit: true` (and `reason` for the stalls
   that counted). A profile that stalls on a large share of its steps belongs later in `roles.implementer`, after the
   profiles that finish. That order is yours to set: L4 never reorders the chain, and the 30 minute limit is not a
   configuration key.

3. In the red step, the line `red: <n> new tests fail, as intended` says that the new tests fail, as they must. The
   agent step that follows is the green step.

4. Read the state from your computer. `l4 status` fetches first (from 0.4.45; before that, do the fetch of
   [4.4](#44-use-l4-status-and-l4-plan-on-your-computer) first). Then:

   ```sh
   l4 status --unit <unit>
   ```

   `Last activity:` shows the newest event of the unit. `Open run:` shows the run that has no end recorded, with its CI
   link. For a delivery plan, `l4 yolo status` shows the same two lines for the current unit.

5. On GitHub, list the runs that are still in progress:

   ```sh
   gh run list --workflow l4.yml --status in_progress
   ```

   A run in this list works, or is stuck. Compare its age with the heartbeat lines in its log. If the heartbeat lines
   stop and the age grows, cancel the run (`gh run cancel <run-id>`). The next run starts the unit again.

6. Know what `l4 status` cannot show:

   - A run shows on the unit branch only from its first step commit. In the first minutes of a run, `Last activity:`
     is from the run before.
   - `Last activity:` can be one step old, because the ledger is pushed at each step commit.
   - A cancelled run shows as `Open run:` with its age, until a later run starts. The age and the link let you check.
   - On GitLab, the job summary of 0.4.5 does not exist. Read the job log.

On GitHub, the summary page of the run also lists each finished task with its attempts, profile and time.

### 4.7 A run ended without a record

`l4 yolo status` calls the open run of the current unit **ended without a record** when the run has no end in the
ledger and one of these holds:

- it is older than its job timeout (`run.started` records `job_timeout_s`; an older record assumes 180 minutes, and the
  text says `assumed`), or
- the forge says that the CI run has completed (a cancel, a timeout, a crash).

```text
open run: r-20261016T1139Z-1a2b started 3h 30m ago, no end recorded: it ended without a record (older than its job timeout (180 min): likely the CI timeout): <link>
Next: the run r-20261016T1139Z-1a2b of openspec:add-x ended without a record (…); the unit continues from its last pushed step: start a run on staging: gh workflow run l4.yml --ref staging
```

**Cause.** The CI cancelled the job (its timeout, or a person), and a cancelled job cannot push its last ledger lines.
The unit is where its last push left it. Nothing holds a lock: the next run, however it starts, takes the unit at once.

**Fix.** Run the command that `Next:` gives. On GitHub it is `gh workflow run l4.yml --ref <base>`; on GitLab it is the
new-pipeline page of the project with `ref=<base>`. A step that the cancelled job had started is done again.

The same `Next:` line appears for an active plan with no open run when the forge says that nothing is running or queued
on the base and the plan is idle for two schedule periods, or no schedule can advance it. The usual cause of the second
case is a base that is not the default branch: see 7.15.

## 5. Prepare your computer for l4 commands

> **CAUTION:** Do step 6 when `origin` does not name the project. Without it, `l4 retry`, `l4 restart`, `l4 archive`,
> `l4 plan --sweep`, `l4 run` and `l4 verify` stop with exit 2 when the token is set.

> **CAUTION:** Do not write the token in a file or in a command line that the shell keeps in its history.

1. Install `l4` at the same version as the pin of your project.
   - Setup-action form: `uv tool install git+https://github.com/<owner>/<harness repo>@<tag or commit>`. A private
     harness repository works with your own git credentials: https with your credential helper or token, or the ssh
     form `uv tool install git+ssh://git@github.com/<owner>/<harness>.git@<sha>`.
   - Vendored form: use `.l4/bin/l4` in the project. Type it from the repository root.
   - Fetched form: use `.l4/bin/l4` in the project. Type it from the repository root. It runs `uvx` with the pinned
     commit.
   - Move it with the pin. From 0.4.60, outside CI, a command that records an event or pushes a commit (`l4 retry`,
     `l4 resume`, `l4 restart`, `l4 questions accept` and `answer`, `l4 yolo accept`, `waive`, `activate`, `resume`,
     `go`, and the others L4-OPS-026 lists) exits 2 before it reads anything when your `l4` is older than the pin:
     `this l4 is <v>, older than the harness this repository pins (<p>, <where>)`. The pin is `harness.version` in
     `.l4/config.yaml`, or the `# vX.Y.Z` comment of the setup action's `uses:` line, read at `origin/<base>` as your
     last fetch left it. Install the pinned `l4`, or use `.l4/bin/l4`. To run the older one anyway, pass
     `--allow-older-cli`: the command runs and prints a warning. `l4 yolo cancel` and the `--withdraw` forms only
     warn, so you can always stop a plan. An `l4` newer than the pin only warns. An `l4` older than 0.4.60 has no
     such check.
2. Clone the project.
3. Switch to `<base>`.
4. Pull.
5. Fetch the unit branches and the lock refs (the command of [4.4](#44-use-l4-status-and-l4-plan-on-your-computer),
   step 1). From 0.4.45 this is optional for `l4 status`, `l4 plan`, `l4 resume`, `l4 run` and `l4 archive`: they fetch
   first themselves.
6. Check that `l4` finds the project.
   - `l4` reads the project from `origin`: `owner/name` of a github.com `origin`, or the host and the path of a GitLab
     `origin`. Most clones need nothing more.
   - If `origin` is another host, set the variable `GITHUB_REPOSITORY` (GitHub):

     ```sh
     export GITHUB_REPOSITORY=<owner>/<name>
     ```

   - For GitLab, you can set `forge.gitlab.api_url` and `forge.gitlab.project` in `.l4/config.yaml` on `<base>`. The
     configured values win over `origin`.
   - If `forge.type` is `auto` and `origin` is on github.com, `l4` uses GitHub. Otherwise it uses GitLab outside CI.
7. If the command needs the token (see the table below), put the token in the environment. The token must be able to
   push and to edit PRs. Use the variable that `forge.token_env` names. The example uses the default name:

   ```sh
   read -rs L4_FORGE_TOKEN && export L4_FORGE_TOKEN
   ```

Outside CI, when that variable is empty, the pushes of these commands use your own git credentials (the keychain, a
credential helper or an ssh key). The calls to the forge's API (labels, pull requests, the start of a run) still need the
token. When the variable is set, the push uses it.

In this runbook, `l4` means the command of step 1. What each command needs:

| Command | Linux with bubblewrap | Agent CLIs | Token |
|---|---|---|---|
| `l4 status`, `l4 plan` | No | No | No. They fetch from `origin` with your git credentials, or with the token when the variable is set (from 0.4.45; `--no-fetch` skips it). |
| `l4 plan --sweep` | No | No | Yes |
| `l4 feedback …` | No | No | No (git only) |
| `l4 retry`, `l4 restart` | No | No | Yes. The labels and the start of a run need it. The push uses your own git credentials when the variable is empty. |
| `l4 resume` | No | No | Yes, so that the note and the labels change |
| `l4 archive` | No | No | Yes |
| `l4 run`, `l4 verify` | **Yes** | **Yes** | Yes |
| `l4 ci start` | No | No | Yes |
| `l4 run --dry-run` | No | No | No. It fetches too (from 0.4.45), like `l4 status`. |
| `l4 doctor` | No | No | No (`--live` calls the agents) |

> **NOTE:** `l4 run` and `l4 verify` need a sandbox. From 0.4.43, outside a CI job, they check this first and stop with
> exit 3 when none can be selected (on macOS: always). The check comes before the refresh of refs, a lease, a worktree
> and the plan step, so a refused command changes nothing: no ledger line, no lease, no worktree, and a delivery plan is
> not stopped. Before 0.4.43, `l4 run --unit <the current unit of a plan>` on a laptop took the lease and made the
> worktree, then failed on the sandbox; the plan then stopped with `setup_failed` for everyone. The message on macOS
> names the ways out: a Linux machine or VM with bubblewrap; let CI do the work (`l4 ci start` starts a run, and
> `l4 retry` continues a halted or escalated unit and starts one); or `sandbox.mode: container` once it exists. A machine
> with only `CI=true` is still a local run for this check. In a CI job nothing changes: a runner without a sandbox
> records `unit.setup_failed` and the plan stops (`setup_failed`, [12.3](#123-procedure-a-plan-is-stopped)).

> **NOTE:** From 0.4.44, `l4 doctor` on your own computer says it before you try: the row `LOCAL-001` (a warning, so the
> exit code of `l4 doctor` does not change) asks the same question the two commands ask and fails with `l4 run/l4 verify
> will refuse on this computer: <reason>`, the reason being the one above (on macOS: the ways out). It passes and names
> the sandbox a run would use (`bwrap`, or `none` with `allow_none: true`). `sandbox.mode: user` and `sandbox.mode:
> container` are not built; the row fails naming the mode (`sandbox.mode: user is not built yet`). `l4 doctor --ci` and
> `--adoption` do not run it, so it cannot fail a CI job. The row `SANDBOX-001` of the SPEC (the full credential and
> isolation probe) is not registered yet, so no row of that name is printed; `LOCAL-001` is the one that reports a
> computer that cannot sandbox. A local run also logs its artefacts line without `(CI: job artifacts)`; only a CI job
> says that.

> **NOTE:** From 0.4.45, `l4 status`, `l4 plan`, `l4 resume`, `l4 run` and `l4 archive` fetch the unit, lock and plan refs
> before they read the state ([4.4](#44-use-l4-status-and-l4-plan-on-your-computer)); the sandbox check above still comes
> first. Offline, give `--no-fetch` to `l4 status` or `l4 plan` (`l4 run --dry-run` takes it too). `l4 run`, `l4 resume`
> and `l4 archive` need the forge even with `--no-fetch`, because their worktree fetches.

> **NOTE:** `l4 archive` on an OpenSpec unit runs the `openspec` CLI on your computer. It needs Node and the pinned
> OpenSpec version (check ENV-003 of `l4 doctor`).

## 6. Start a run

Each CI run checks out the head of `<base>`, plans all units and runs the units that have a next action. You cannot
start a CI run for one unit. A run that you start on a unit branch does the same as a run on `<base>`. `l4 retry`
and `l4 restart` start a run for you when the forge token is set, unless you add `--no-run`; without the token
they print `start a run with: …`, and you do that.

**From your computer, on either forge:** `l4 ci start --if-idle 12m` (from 0.4.43; it needs the forge token). It starts
the run on `<base>` only when no run of the harness is queued or running on any branch (the job holds one lock for the
whole repository, so a run on a unit branch or a scheduled run counts) and, with `--if-idle`, the last run ended at least
that long ago (`12m`, `90s`). It prints what it did or why it did not. Exit 0: a run was started, or a run is queued or
running, or the last one is recent (a loop that calls the command goes on). Exit 3: the token is missing, the forge
refused, or the forge could not tell (a listing that failed); nothing was started. Exit 2: the duration is wrong. Use it
in place of a `gh workflow run` loop. Two callers a few seconds apart can still both start a run, because GitHub lists a
new run late, and the time is the difference between your clock and the forge's.

**On GitHub:**

- In the browser: **Actions > l4 > Run workflow**, select the branch `<base>`, then **Run workflow**.
- With the GitHub CLI:

  ```sh
  gh workflow run l4.yml --ref <base>
  ```

**On GitLab:**

- In the browser: **Build > Pipelines > Run pipeline**, select `<base>`, then **Run pipeline**.
- With the API: `POST /projects/<id>/pipeline?ref=<base>`, with a token that can run pipelines.

**Other ways that a run starts:**

- The schedule. On GitHub, `ci.schedule` sets it (the default is every 30 minutes), and GitHub runs it from the workflow
  file on the **default branch**, with the pin that file has (see [7.15](#715-use-a-separate-base-branch-for-example-l4main)). On GitLab, `l4 setup gitlab --cron`
  makes it (the default is `*/30 * * * *`).
- A push to `<base>`, for example a merge.
- A push to a unit branch. [Section 9](#9-what-your-push-does) gives the exceptions.

**Rules:**

- Only one run works at a time (`concurrency: l4` on GitHub, `resource_group: l4` on GitLab). A new run waits. GitHub
  keeps only the newest run that waits.
- **Re-run jobs** and **Retry** use the commit of the first run. After you push a correction to `<base>`, start a new
  run (this section).
- A job stops after 180 minutes. The harness starts one more run only if a step was handed back or units remain at the
  soft deadline and `ci.continuation` is `dispatch`. It starts exactly one (on GitHub a `workflow_dispatch` of
  `l4.yml`, on GitLab a pipeline on the base), also when another unit of the run exits 11, 12 or 13. A run in which no
  step started starts none and warns, and the warning names the fix of the budget's source: raise `ci.time_budget` (or set it to auto) when the budget is `ci.time_budget`, raise the job's timeout (`CI_JOB_TIMEOUT`) on GitLab, else raise `timeout-minutes` and `L4_JOB_TIMEOUT_MINUTES`.
- The soft deadline is `ci.time_budget` minus `ci.soft_deadline_margin` (default 20 minutes), counted from the start of
  the job (`L4_JOB_STARTED_AT`, written by the first step `job start` of the GitHub workflow; `l4 upgrade` adds it).
  Before each step and each verification round, the harness compares the time left with the step's estimate (the
  longest step of that kind in this run or recorded for the unit, at least 10 minutes) and does not start a step that
  does not fit. The first step of a run always starts. A step still running at the soft deadline gets SIGINT, then
  SIGKILL after 5 seconds, and is handed back: the ledger records `deadline.reached`, the step does not count as an
  attempt, the phase does not change, and the run exits 10. The next run continues from the last pushed step. The
  work of a stopped step is lost.
- A step that is stopped twice at the soft deadline (the same task and phase, or the same verification round) does not
  fit in one job. The unit halts with `deadline_repeated`, and the reason shows the time left against the estimate for
  both stops. Raise the budget's source, or split the task, then `l4 retry --unit <unit> --reason TEXT`: the reason says
  `raise ci.time_budget (or set it to auto)` when the budget is `ci.time_budget`, `raise the job's timeout
  (CI_JOB_TIMEOUT)` on GitLab, and `raise timeout-minutes and L4_JOB_TIMEOUT_MINUTES` on GitHub.
- `l4 doctor` (`CFG-012`) and `l4 run` refuse a set `ci.time_budget` that leaves less than 10 minutes after
  `ci.soft_deadline_margin` (`ci.time_budget 21m minus soft_deadline_margin 20m leaves 1 min, less than one step
  (10 min)`): `l4 run` exits 2 before any unit. The fix is `ci.time_budget: auto`, the job's own timeout. A set budget
  that is shorter than the job's timeout by more than the margin is a warning, in doctor and once in `l4 run`.
- Failed attempts count across runs: `implementer.max_task_attempts` and `implementer.escalate_after` read the task's
  failed attempts since its last commit, retry, resume or restart. A run that hands back and continues does not give a
  task fresh attempts, and it continues a step that an earlier run moved to a later profile of `roles.implementer` on
  the profile that move went to, even when it selected an earlier profile: the move is asked again from the profile
  that it started from (`implementer.escalated`). A cheaper profile that the step has moved past gets no attempt of that
  step until `l4 retry`, `l4 resume` or `l4 restart` starts a new window. Each continuation is one more run of a delivery plan, so `limit_runs` is reached sooner
  (`l4 yolo resume --extend-runs N`).
- From 0.4.60 an answer that unfreezes a frozen file for a task's green step (yours, an agent's or the delegate's)
  starts a new window for that green: `task.attempts_renewed{questions, failed}` in the ledger, and the attempt numbers
  go on. Each question renews once, and a task gets at most two renewals that clear a failure between two `l4 retry`,
  `l4 resume` or `l4 restart`. An answer that unfreezes nothing renews nothing (L4-IMP-104).
- From 0.4.63, a run that merges your answer while it works records it (`question.answered`) before it
  starts the task again that the question held. The unfreeze of the answer, the label `l4:needs-answers` and `l4
  status` then agree in the same run (L4-QMD-012). A `questions.md` that the run cannot read is noted once as
  `guard.violation` with `rule: questions file`, and the run stops on it as before.
- From 0.4.63, an answer can correct a wrong red test of the same task in place. When the test is a Python
  test that the task's own red step wrote, and your answer names its test file, red changes that test and not a copy
  (`task.red_unfrozen` before the step, `tests.superseded` with `reason: answer` before `task.red_ok`). The answer
  lets red correct the test in place only: red still cannot change a test of the base, of another task or of the
  parent unit, and a test file of another language is opened for green only (L4-IMP-123).
- From 0.4.63, green needs every red test of the task to pass, not only the tests of the last red step.
  When an earlier red step wrote a test that still fails, the reason of the failed attempt says `written by an earlier
  red step of this task` and names its red commit. If no change of the code can make the test pass, the agent reports
  `blocked`. Answer that question and name the test file. A red test that a person removed is dropped and is listed in
  `task.earlier_red`; a step's own move keeps it required, and so does a test that still exists (a skip). To release a
  test that a step removed, restore it in your own commit, or remove it again in a commit of yours (L4-IMP-124).
- From 0.4.60, before red, green or a fix chore fails an attempt only because one to five pre-existing tests failed,
  it runs its test gate once more (`test-recheck`). A test that passes there does not fail the attempt, and
  `verification.md` lists it under `Pre-existing tests that passed on a task step's re-run`. A test that fails again
  fails the attempt with `; failed again on a re-run (L4-IMP-105): <ids>`: the step really broke it, or it fails
  every time on this runner. Read `task.tests_rechecked` with `l4 status --unit <unit> --events --type
  task.tests_rechecked`.
- When `gates.test.red_check` is `targeted` (the default is `full`), a red step that only added new test modules
  runs only those files, as the gate `test-targeted`, and every other red step runs the whole suite as before. To turn
  it on, set `gates.test.targeted` to your test command with the report options and `{files}` as a word of its own (for
  example `npx vitest run --reporter=junit --outputFile=.l4-out/junit.xml {files}`), run it and the whole command once
  and compare the test ids they print (a targeted command that names the tests differently fails every green of the
  unit), then set `red_check: targeted`. Move the pin first: a harness that does not know the key does not load it, so
  remove the key before you move the pin back. Read what ran with `l4 status --unit <unit> --events --type
  task.red_ok` (`check`, `files`) and `--type task.red_check_full` (one record per step that ran the whole suite, with
  `why`). A `why` that repeats (`no_report`, `file_without_tests`, `existing_tests_ran`, `id_without_file`) means the
  command does not fit: fix it or set `red_check: full`. A targeted run that times out fails the attempt (a new test
  that hangs). Green and verification still run the whole suite (L4-IMP-117..120).
- If a green in a unit that has a targeted red fails a test that passed in the base report, the harness records
  `task.red_check_disabled` once and the unit's later red steps run the whole suite (`task.red_check_full{why:
  unit_switched}`). For a task whose own red was targeted it does the same when green finds no result for a red test,
  when its whole run has a collection error that names a file of that red (`why: green_collection`), or when it has no
  readable report or times out (`why: green_no_report`), and the attempt's reason ends with `; the red step of this task
  ran only its new test files (L4-IMP-122): ...` (not for a missing report). The record is read from the unit's ledger,
  so it is made also when you have set `red_check` back to `full`. The red files are frozen in green, so green cannot
  repair a new test file that breaks an old test or does not collect. With the regression text or the collection text,
  answer the question that green raises about the frozen test file: an answer that names the file unfreezes it for green
  (L4-IMP-015); without a question, `l4 restart`. With the text that says the whole suite reports the tests under other
  ids, fix `gates.test.targeted` and `l4 restart` (an unfreeze is no help). A restarted unit has a new ledger and reads
  the key again: set `red_check: full` first to keep the whole run. A run that restarts a task after a deadline, a retry
  or an answer resumes at green: it measures the base of a targeted red with the red's files removed from the work tree
  for its one whole run (put back byte for byte), so green sees an old test that those files break. When the red commit
  does not match its record, or the files cannot be put back exactly, it measures at the red commit as for a whole red
  and records `task.red_check_disabled` (`why: resume_files` or `resume_put_back`, `attempt: 0`). `l4 retry` and `l4
  resume` keep the switch (L4-IMP-119, L4-IMP-121, L4-IMP-122).
- From 0.4.58 a green attempt that passed every test and failed only its lint or type gates is a near pass
  (`task.attempt_failed` has `near_pass: true`). The next green attempt of the task in the same run starts from its
  changes, as uncommitted changes on the red commit, also when another profile runs it, and its prompt has a
  `near pass` block. L4 applies a near pass once. `task.near_pass_applied` records the attempt and the files that the
  next attempt started from. `task.near_pass_dropped` records why it did not (`replay`: a held step to replay came first;
  or the error of a patch that does not apply). A later run (a retry, a resume, the run after a soft deadline) starts
  from the red commit.
- From 0.4.58 the implementer can run the `gates.lint` and `gates.typecheck` commands itself before it finishes a step.
  L4 still runs them after the step, and only that run decides the attempt.

## 7. Procedures for each state

### 7.1 `awaiting_human`: a question waits for you

**Causes:**

- An agent cannot continue a task without a decision, and the clarifier agent cannot answer.
- The spec has a contradiction or an open question.
- The verdict is `NEEDS_HUMAN`. The judge cannot decide whether a criterion is met, or a finding or a hold needs a
  decision. These are **verdict questions**.
  When the judge gave no answer in a round (the hold `the judge's reply was discarded …`), from 0.4.49 a criterion
  that an earlier round's judge passed is not asked again if nothing it rests on changed: its reason ends with
  `(carried)` and the ledger has `verify.carried`. Only the criteria that a changed or new test traces, and the hold,
  are asked. Answer the hold: until it is answered the unit cannot pass.
  From 0.4.51 a reply that still breaks the schema (`… schema_invalid: …`) is held only when no other independent judge
  of `roles.judges` was left to ask: the ledger has a `verify.judge` row with `reply: discarded` for each judge that was
  tried, and `verification.md` names the last one. If one judge's replies are discarded round after round, move it
  later in `roles.judges` or replace it.

- A check that L4 could not decide (a **harness question**, kind `harness`). The agent was not charged: see the
  procedure below.
- A question titled `Task <k> (<phase>) left a clause of <criterion> unasserted: …` (kind `ambiguous`). The red, green or single step of task `<k>` listed that clause of a
  scenario in the `unasserted` field of its result, because its tests leave the clause unasserted or its code would have
  to choose what the spec does not settle, and the step was **not kept**: its changes were discarded, no attempt was
  counted, and the task stays pending, so the unit cannot reach verification while the question is open. The question
  quotes the clause and the reason. Answer with what the clause means for this task (the value or behaviour the code
  must have), or that it stays unasserted. The next step of the task reads the answer in its prompt, and the judge
  checks the code against it. A task asks about a criterion once: a later step that lists the same criterion again is
  kept, and the judge gets those clauses in the section `Clauses the implementer's tests do not assert`. An answer
  is for the text of the criterion it was given for: if you edit the body of that scenario afterwards (the criterion id
  hashes the scenario's name, so it stays), the clause is asked again. A question you dismiss settles the clause with no
  answer: the judge is told `(dismissed)`. The delegate answers such a question where the unit is in its scope and
  `ambiguous` is in `delegate.kinds`; these questions count against `delegate.max_answers_per_task` (default 3, per task:
  a fourth clause of one task waits for you), and a step can raise up to six against `delegate.max_questions_per_run`
  (default 5, the rest wait for the next run). A step whose `unasserted` list is malformed (an item with no `why` or
  `clause`, an id such as `Req 1.2`) or names a criterion id the unit does not have is **not** a question: it is a
  failed attempt (`task.attempt_failed`, reason `the agent's result is invalid: unasserted item 2 has no why`), counted
  against `implementer.max_task_attempts` like any invalid result, and the next attempt's prompt names the problem.
- The **delegate** is on (`delegate.enabled: true` on `<base>`) and it escalated a question to a person: see
  [the procedure for the delegate](#procedure-the-delegate-answered-or-escalated). Without the delegate, or while it has
  not yet looked at a question, the unit waits for you as above.

A question of a fix unit does not move the unit to `awaiting_human`. The unit stays in `fixing` with exit 11 and the
labels `l4:fixing` and `l4:needs-answers`. The heading is ``### Waiting for you: a human answer (fix unit `<name>`)``.
`l4 plan` says `fixing: fix unit questions open: …`.

**Procedure: a unit in `fixing` whose fix unit cannot move** (since 0.4.61; L4-VER-095). The case: the
unit failed on the finding `existing tests are skipped in a changed test file` on an older harness, its fix unit has one
task for that finding, and the task asked a question because a fix unit cannot change test files. No answer lets the task
run. `l4 status` shows `fixing` with `fix unit questions: Q-NNN`. Do these steps **in this order**:

1. **Upgrade the pin first.** `l4 upgrade --harness-ref <release>` for the release that has this change, merge it to the
   base branch, and use an `l4` of that pin or newer for the next steps (an older `l4` refuses `l4 retry` of a unit in
   `fixing`, and refuses state-changing commands when it is older than the pin).
2. **Retry the unit.** `l4 retry --unit <unit> --reason "<why>"`. It is accepted only when every pending task of the
   open fix unit waits on an open question. If a task can run (nothing holds it, or the question was answered), it
   exits 2 with `the fix unit <name> is running: the harness continues it at the next run`, and records nothing. The
   run that follows, in commits of the harness (`L4-TDD: already-done`), ticks each pending task of the fix unit with
   the reason `closed by l4 retry: <why>`, sets the question that held it to `superseded by retry` (the text stays; it
   is not open, and `l4:needs-answers` goes), ends the fix unit and verifies the unit again in a fresh round. If an
   answer came between the retry and the run, the run closes nothing and records `fix.close_skipped`. The fix round
   that the closed fix unit used stays counted. Until that run, `l4 plan` says `implement` with `fix unit <name>:
   closed by the retry at the next run`, in place of `fixing: fix unit questions open`. The ledger shows the steps:
   `unit.retried` with `close_fix_unit`, then `question.superseded`, `task.done` and `fix.done`, each with
   `closed_by: retry` (read them as in [4.5](#45-read-the-ledger)).
3. **Answer the hold.** The fresh round, under the new harness, raises the hold above and no finding for the skipped
   tests. Answer it as the bullet in this section says.

Why not tick the task yourself: a commit of yours that changes the fix unit's folder (other than its `questions.md`)
is a blocker of step 1, `a protected path was changed`. No fix step can repair it, and it spends the last fix round.
Why the pin comes first: on the old harness the fresh round raises the same major finding again, a new fix unit
(the last of three rounds) is written for a finding that no fix can make, and that round is spent. `l4 status` of such a unit
names `l4 retry` as the way to close the fix unit.

**Procedure: the command**

`l4 questions` reads `questions.md` on the unit branch on `origin`, not in your work tree. It needs the forge
credentials of section 5 and push permission on the unit branch. `accept` and `answer` write one commit to the unit
branch and push it, without force. The commit has `[skip ci]`, so the push starts no run: the command asks the forge to
start one on the base branch only when the forge token is set, and otherwise prints `start a run with: …`. The command changes only the
`- **Status:**` line, the `### Answer` text and the index row of the question.

1. List the open questions of the unit:

   ```sh
   l4 questions --unit <unit>
   ```

   A question that has a draft answer shows `draft` in place of its kind. Without `--unit`, the command lists the
   questions of every unit that has a branch on `origin`. Add `--json` for machine output.

2. Read one question:

   ```sh
   l4 questions show Q-NNN --unit <unit>
   ```

   The output shows the section, what `accept` would take, each frozen test path that an accepted suggestion would
   unfreeze, and the `Next:` commands. For a question of a fix unit, give the fix unit: `--unit <framework>:<name>-fix-<n>`.
3. Give the answer in one of two ways:

   ```sh
   l4 questions answer Q-NNN --unit <unit> --text "<your answer>"
   l4 questions accept Q-NNN --unit <unit>
   ```

   `answer` writes your text and sets the Status `answered`. `--text -` reads the text from standard input. `accept`
   sets the Status `accepted`: it takes the suggestion of the clarifier. Do not use `accept` for a verdict question.
4. To see the change first, add `--no-push`. The command then prints the diff and the commit message, and writes
   nothing.
5. Make sure that the output says that the commit was pushed and what happened to the run: `run started on <base>`, or
   `start a run with: …` (no forge token, or the forge refused: do the command in the line). The run moves the unit when your
   answer frees a task. `l4 plan` then shows `answers submitted: Q-NNN`.

   You may answer while a run works on the unit. When the unit branch's ledger shows such a run, the output has one more
   line after `pushed …`: `[l4] questions: run <id> works on <unit> (started <n> min ago): it takes this answer at its
   next push, or the next run does`. The answer is written and pushed, and nothing else is needed: the run merges your
   commit into its own work at its next push of the unit branch (a merge commit of the harness; `push.merged` in its
   ledger) and its next step reads the answer, or the next run reads it. The run records it before it starts the task again that the question held (L4-QMD-012). Do not wait for the run to end, and do not
   answer again. The line is information only. It does not appear for a run that has ended without a record (older than
   its job timeout plus 5 minutes, or its CI run is completed), and the command refuses no answer for it. Only what you
   push to the `questions.md` of the unit (or of its fix units) is merged this way: if you push other files to the
   unit branch while a run works, see [7.12](#712-red-job-exit-1-2-or-3).

The command stops with exit 2 and changes nothing when the answer cannot be taken. The output has `questions: <cause>`
and a `Fix:` line. The causes are: the question is not `open` (use the hand edit to change an answer that a run
already took), the question has a draft answer, the unit is finished or a run works on it now, a verdict answer does
not start with `accept` or `reject`, the text has a line that the file reads as structure, or the branch moved since
the fetch (run the command again).

> **NOTE:** If the caller is an agent (an agent marker is set in the environment, or standard input is not a
> terminal), the command writes only a question of a kind in `clarifier.auto_accept_kinds` (default `technical`), not
> a verdict question, and only when the answer names no frozen test path of a task that the question holds. A person
> runs every other write. Or set `clarifier.answer_by_agents: true` in `.l4/config.yaml` on `<base>`. The key on the
> unit branch does not count.

**Procedure: the delegate answered or escalated**

The delegate is a strong model that the project configures (`delegate:` and `roles.delegate` in `.l4/config.yaml`). It
is **off unless the base branch turns it on** (`delegate.enabled: true`), and it acts only on units in scope: with the
default `delegate.scope: yolo`, the current unit of an active or waiting plan and its fix unit; with `scope: all` also a
unit in no plan file while no plan is active. A held unit, a unit of a stopped or cancelled plan and a finished unit are
never in scope. It runs at the end of the run that parks the unit (after the clarifier), or in a later run through the
planner action `delegate`, and it asks once per question, oldest first. It reads the repository read-only, checks what it
claims against the unit head, and writes its answer with the same edit and commit as `l4 questions`. It never answers a
question twice.

How many questions one run asks (0.4.44): the pass at the end of a run that did work for the unit (an agent step, a
gate, a verification) asks at most `delegate.max_questions_per_run` (default 5) and asks for the next run for the rest. A run
that did nothing for the unit before the pass (the planner named `delegate` and the run exists only for it, for example
after a verification round raised 30 verdict questions, one per held criterion) is not bound by that number: it asks every
question that is due until one of three things ends it. The first deferral for lack of time (the soft deadline, `delegate.timeout`
left in the job) ends the pass: the rest wait for the run that deferral asks for. A cost limit escalates the rest to you
with the cost reason: `delegate.max_cost_usd_per_unit` (default $15 over the unit and its fix units; a call needs
`delegate.max_cost_usd_per_answer`, $3, left) and the plan's share, `delegate.plan_cost_share` of `limits.max_cost_usd`.
Both are your settings, and the harness does not change them: with the defaults a flood of verdicts still reaches you after
about 12 calls, and the saving of the change is about one run per flood, not most of them. Raise `max_cost_usd_per_unit` to
let the delegate go on. The unit does not continue in the same run in either case. The ledger holds `delegate.pass` at the
end of a pass with `bound` (`cap`, `none_due`, `deadline` or `cost`) and `delegate_only` (`l4 status --unit <unit> --events
--type delegate.pass`).

From 0.4.53 the verdict questions of one round share calls: up to `delegate.batch_size` (default 5) questions with the
same askers go in one call, and each answer is still checked and committed on its own. A flood of 30 verdict questions
takes about 6 calls in place of 30, so it usually stays inside the cost cap. A batch of N needs N answers' cost left
(`max_cost_usd_per_answer` each), and is made smaller when less is left. When a batch call times out, each of its
questions is asked alone the next time. `delegate.pass` also records `calls`, the number of calls the pass made. Set
`delegate.batch_size: 1` on `<base>` to ask one question per call as before.

1. **To turn the delegate on**, a person changes `.l4/config.yaml` on `<base>` (a key on the unit branch does not count).
   `l4 init` wrote the change as comments at the end of the file: remove the leading `# ` of the lines that begin with a
   single `#` (the lines that begin `##`, the file's header, its `## TODO:` lines and the note above the block, are text). By hand, the result is:

   ```yaml
   profiles:
     codex: {adapter: codex, vendor: openai, auth: subscription, model: gpt-6.1-sol}
     claude-code: {adapter: claude-code, vendor: anthropic, auth: subscription, model: claude-opus-5-5}
     delegate-sonnet: {adapter: claude-code, model: claude-sonnet-5, auth: subscription, vendor: anthropic}
   roles:
     implementer: [codex]
     judges: [claude-code]
     delegate: [delegate-sonnet]
   delegate:
     enabled: true
     scope: yolo        # yolo: the current unit of a plan; all: also units in no plan
   ```

   Pin a model on every implementer and judge profile: under the default `delegate.independence: model` the harness
   compares models, and a profile with no model vetoes every delegate. A `kiro-cli` implementer or judge with the
   literal `model: auto` has no known model, so it vetoes every delegate too: pin a model, or set `independence:
   profile`. Five adapters serve the role: `claude-code`, `codex`, `opencode` (OpenCode 1, or OpenCode 2 with `options.cli_major: 2`), `kiro-cli` and `copilot-cli`. A `command` profile or a
   backend profile does not. Each runs in a read-only mode that L4 builds from an allow-list (read, glob and grep of the
   unit head in a detached worktree; no edit, no command, no network beyond the model). `opencode`, `kiro-cli` and `copilot-cli` reply
   in their last message. A strong chain first, a free model last:

   ```yaml
   profiles:
     delegate-opus: {adapter: claude-code, model: claude-opus-5-5, auth: subscription, vendor: anthropic}
     delegate-sol: {adapter: codex, model: gpt-6.1-sol, auth: subscription, vendor: openai}
     delegate-free: {adapter: opencode, model: "opencode/<a free Zen model>", vendor: "<its maker>"}
   roles:
     delegate: [delegate-opus, delegate-sol, delegate-free]
   ```

   **A free model answers technical and harness questions only.** A free-tier model (an OpenCode Zen id `opencode/…`, or
   an id that ends in `:free`) never answers a `verdict`, `product` or `ambiguous` question, whatever its options say.
   `profiles.<name>.options.delegate_kinds` narrows the kinds a profile answers further. A question that no profile may
   answer escalates with `no delegate profile answers <kind> questions`. `l4 doctor` checks the chain (`DLG-001`;
   `DLG-002` warns for a profile that would answer verdict questions).

   While the delegate is off, a unit that waits on questions it could answer, and that would be in its scope, shows one
   line after `Next:` in `l4 questions`, `l4 status --unit` and `l4 yolo status` (and `delegate_hint` in their
   `--json`), and at the end of the waiting section of the sticky note:

   ```
   Hint: the delegate can answer these questions in CI: set delegate.enabled: true and roles.delegate in .l4/config.yaml on main (docs/runbook.md 7.1, the delegate).
   ```

   There is no line when the delegate is on, when the unit is out of scope (with `scope: yolo`, a unit in no plan is
   out of scope: `scope: all` reaches it), when no open question is of a kind it answers, or when the harness cannot
   read the configuration on `<base>`.
2. Read what it did. `l4 status --unit <unit>` prints one `Delegate:` line per question it decided:

   ```
   Delegate: Q-003 answered by the delegate (claude-opus-5-5 via claude-code, $0.42)
   Delegate: Q-004 escalated by the delegate: no project document decides this
   Delegate: Q-005 deferred until 10:30
   ```

   `l4 status` gives the unit the REASON `Q-004 needs a person (the delegate escalated)`, and `l4 yolo status` prints
   `delegate: 1 answered, 1 escalated (Q-004: <reason>)` and the delegate's cost against its share of the plan's cost.
   On the branch, `questions.md` has a line `Answered by: the delegate (<model> via <cli>)` or `Escalated by: the
   delegate (<model> via <cli>): <reason>` under the Status of the question. The commit of an answer has the subject of
   `l4 questions`, the body line `By: delegate (<model> via <cli>; profile <name>)` and `Via: l4 delegate`. The sticky
   note lists the answers under `Answered by the delegate`, and the escalations under `Needs a person (the delegate
   escalated)` with the reason.
3. **An answered question.** Nothing is waiting for you. The delegate pushed the answer and asked the forge to start the
   next run on `<base>`; that run reads the answer as it reads a person's, and the unit goes on. `l4 plan` shows
   `answers submitted: Q-NNN`. The implementer sees the answer in a block with `by="delegate"`. Read the answer and the
   `checked` claims in the ledger (`l4 status --unit <unit> --events --type delegate.result`). If it is wrong, change the
   answer by hand before the next run reads it ([the hand edit](#procedure-the-hand-edit)): the answer is then yours.
   After a run read it, a changed answer starts a fix unit "apply clarification Q-NNN".
4. **A verdict or a harness question the delegate accepted.** The accept is a model's decision and it is labelled so
   everywhere: `human.verdict{by: delegate}`, proofs with `via: delegate_override`, and `accepted by the delegate
   (<model> via <cli>) through Q-NNN` in the judge's view, `verification.md`, the PR note and `l4 yolo report`. A
   person's calibration label is never made from it. Outside a plan the accept only moves the unit on (the next round,
   then `in_review`): **nothing is merged**. In an active plan with `merge: auto` the plan's guarded merge applies as for
   a person's accept (L4-YOLO-008). Look at `verification.md` before a merge you do not want.
5. **An escalated question.** The question stays `open`. The PR has the label `l4:needs-person` (and `l4:needs-answers`),
   and a plan waits with `unit_awaiting_human`, naming the question, and starts no next run. Read the reason on the
   `Escalated by:` line. Common reasons: `no project document decides this` (the question needs a decision of the
   project), `no independent delegate` (every profile asked or judged the question: see `delegate.independence`),
   `delegate answer limit of task <k> reached (3)`, `delegate attempts used (2)`, a cost cap (the plan's share, the
   unit cap), `the answer would unfreeze <path> of task <k> (delegate.unfreeze is false)`, `the answer would unfreeze <path>
   of task <k>, a test-support file: …` (`delegate.unfreeze: true` opens a frozen test file only, never a
   test-support file such as `conftest.py`: that change is a person's), `a fix task cannot change <path>: …` (the question
   is a fix task's and the answer names a test or test-support file: a person commits that change on the unit branch,
   then answers), `the answer would unfreeze <path> of task <k>, a file of a fix task: …` (`delegate.unfreeze` opens
   nothing in a fix task), `checked <path:line> does not resolve` (the reply is discarded), `checked <ref>: the quote of <ref> is shorter than 12
   characters` (from 0.4.44 a quote under 12 characters, whitespace folded, is refused by that name, not as `does not
   resolve`; it is retried once like an unresolved reference, within `delegate.max_attempts_per_question`, and the prompt now
   says that a quote is at least 12 characters, copied word for word), `the reply was discarded: the reason has <n>
   characters: the limit is 1000` (or `the reply has <n> checked entries: the limit is 20`, `a checked <ref|quote|claim>
   has <n> characters: the limit is <m>`: a reply over a length limit is asked again within
   `delegate.max_attempts_per_question`, and its prompt says which limit and by how much; a delegate's own escalation over
   the limit is not asked again: it is escalated at once, and its reason, the delegate's first 1000 characters, ends
   `… [cut at 1000 of <n> characters]`), `no profile
   is configured for it under roles`, `no delegate profile answers <kind> questions` (the free-model rule), `kiro-cli
   served <m>, the profile names <p>` (pin the model that the profile names, or the one that served), a reject without a
   `WHEN … THEN …` where the rules need one (a finding that cites no criterion, a hold other than a scope, coverage or
   judge-view hold), a reject of a judge-view hold (always a person's finding), a missing login or CLI of every delegate
   profile. Answer it like any question, with the command of this section:

   ```sh
   l4 questions answer Q-NNN --unit <unit> --text "<your answer>"
   ```

   The next run records `question.answered{by: human}` and the label `l4:needs-person` goes when no escalated question of
   the unit is open. The plan continues by itself at the run that reads the answer. **A decision is final for its
   raise.** The delegate never asks again a question that it answered, escalated or whose reply it discarded, also after
   `l4 upgrade` or a change of the configuration; a person's answer ends it, and a new `question.raised` of the same id
   is a new question.
6. **A deferred question** (every delegate profile is cooling, a call timed out, or the job had no time left). The unit
   stays in `awaiting_human` (exit 11) without the label `l4:needs-person`, and the delegate asks again at the first run
   after the time shown. After `delegate.max_attempts_per_question` (2) calls and deferrals in all, it escalates. A
   deferral for lack of time (`reason: soft_deadline`) made no call and is not an attempt, so it never escalates the
   question; when the third in a row happens the harness asks for no further run, and the delegate waits for the next
   scheduled or pushed run (L4-DLG-026). It never parks the unit in `waiting_capacity`.
7. **To turn the delegate off**, set `delegate.enabled: false` in `.l4/config.yaml` on `<base>` (a key on the unit
   branch does not count). Answers it wrote stay; an escalated question stays open for you. With `roles.delegate: []`
   every question escalates with `no profile is configured for it under roles`. To keep it on but narrower, set
   `delegate.kinds` (for example `[technical]`), `delegate.scope: yolo`, or the limits (`max_answers_per_task`,
   `max_cost_usd_per_unit`, `plan_cost_share`).

A line `By: delegate` that a person or an agent typed into a commit is not believed: the harness counts it as an agent's
answer unless its own ledger records the delegate's answer. An agent never writes it.

**Procedure: the hand edit**

The hand edit is the other way. Use it to change a question that the command refuses, or when you cannot run the
command.

> **CAUTION:** Change only the answer and the `- **Status:**` line of the question. Do not change the index table at the
> top, the ids or other sections.

1. Switch to `<branch>`.
2. Pull.
3. Open the file `questions.md` of the question: `<unit folder>/questions.md`, or `<unit folder>-fix-<n>/questions.md`
   for a fix unit.
4. Find the section `## Q-NNN: …` of the question.
5. Write your answer under `### Answer`, below the line `<!-- write below this line -->`.
6. Set the line `- **Status:**` of that section to one of these values:
   - `answered`: your own answer.
   - `accepted`: you accept the suggestion of the clarifier as it is written. Use it only when the section has one.
     Do not use it for a verdict question.
   - `dismissed`: the question is not important now. Do not use it for a verdict question.
7. Add the file to the commit. For a fix unit, the path is `<unit folder>-fix-<n>/questions.md`:

   ```sh
   git add <unit folder>/questions.md
   ```

8. Commit:

   ```sh
   git commit -m "answer Q-NNN"
   ```

9. Push:

   ```sh
   git push
   ```

A push to a unit branch runs that branch's own copy of `l4.yml`, which can be older than the base's and pin an older harness; the harness then does no work. So start the run on the base branch: `gh workflow run l4.yml --ref <base>` (GitLab: new pipeline on the base branch). The unit moves when your answers free a task. `l4 plan` then shows `answers submitted: Q-NNN`. `l4 questions accept` and `answer` do this for you when the forge token is set: their commit has `[skip ci]` and the command starts the run on the base (`--no-run` skips it); without the token they print how to start one.

**For verdict questions** (`- **Kind:** verdict`; the title starts with `Criterion C-…`, `Finding F-…` or `Hold H-…`):

- Set the Status to `answered`. Do not use `accepted` or `dismissed` for a verdict question. The harness reads
  `dismissed` as `open`. The note and `l4 plan` then say `Q-NNN: a verdict question cannot be dismissed: start the
  answer with accept or reject`.
- Start the answer with the word `accept` or `reject`. Then give your reason. With the command, use
  `l4 questions answer` and the same words in `--text`. `accept` waives a criterion, a finding
  or a hold.
- A `reject` fails the criterion and starts a fix round, but only while fix rounds are left. Otherwise the unit
  escalates.
- To tell the fix what is wrong, end the reason with a sentence `WHEN … THEN …`. Write `WHEN` and `THEN` in capital
  letters. Everything after `THEN` to the end of the answer is the THEN clause. The fix must make the scenario true.
  The scenario is required for a rejected finding that has no criterion, and for a rejected hold of any kind other
  than scope, coverage, judge view or skipped tests (for example `diff coverage: not measured: …`). That hold becomes a behaviour
  finding with the scenario as its task. Without the scenario the unit escalates, and the question of such a hold
  says so: it does not promise a fix unit.
- Without a `WHEN … THEN …`, the fix is checked against the criterion as it is written (the question's own criterion,
  or the one the finding cites); a finding with no criterion needs the sentence. The judge's suggested fix is not used
  for a reject: for a spec gap it describes what the code does now. To pin it, end your reason with it. When you
  reject both a criterion and a finding about it, both reasons go into the fix unit, and the `WHEN … THEN …` of each
  is pinned, the finding's first (the last one in a reason, so a reason may quote the criterion's and then give its own). A spec gap's bare
  `reject` (no reason) is refused by `l4 questions answer` (exit 2): add a reason, or a `WHEN … THEN …`.
- A hold `judge view: …` (harness 0.4.18 and later) says the judge could not see all of the diff: one file longer than
  one part (120000 characters), or a diff that needs more than 8 parts. A diff of several files is judged in parts, so
  most large diffs raise no hold; lock files (`uv.lock`, `package-lock.json`, …) are one line each and never raise
  one. Answer `accept` when you checked the files the hold names yourself; the question lists every unseen file (the hold's
  text names five), and your accept is bound to the content of those files: when one changes, the hold is asked again. A `reject` stops the unit
  (`judge_view_rejected`, [7.3.3](#733-escalated-with-judge_view_rejected)): a fix unit cannot shrink a diff, so no
  `WHEN … THEN …` makes a fix of it. Split the change into smaller units instead.
- A hold `skipped: existing tests in `<path>` were also skipped in a base report, and the file adds or changes no skip the
  harness reads (<n> tests)` (since 0.4.61; L4-VER-092 to L4-VER-095) says that the unit changed a test file,
  the gate's report holds old tests of that file as skipped, and the harness found nothing that the unit added to skip
  them. The usual cause is an environment the gate does not have: a docker-compose stack, a service, a variable
  (`skipif(os.getenv("…") != "true")`). Before this release the same case was a major finding that nobody could waive,
  and the fix unit that came from it could not change a test file. The question lists the test ids and says what was
  compared, and no more: (1) the tests were also **skipped in a base report**, the base's tests on the base's code, named
  by its source (`step 1 base run`, `an earlier round's record`, or `a base worktree run`, the one run that this check can
  add to a round, only when the first two have no statuses; the run's statuses are written into that round's
  `integrity.base_tests`, so the next round reads them and a unit with many rounds runs it once); (2) the file adds or
  changes no skip construct that the harness reads (decorators, marks and skip calls, an alias of pytest or unittest, a
  marker added at run time, a mark under a module-level `if`, `try`, `with` or `for`, in the test, its class, the module,
  or a fixture or helper of the file), and changed nothing inside the file that decides whether an unchanged skip skips:
  the flag a `skipif` reads, the condition of a guard `if not os.environ.get("S"): pytest.skip(...)` and the setup before
  it, a helper, fixture or `setUp` the skip uses, an import it reads, a base class, a `pytestmark`; (3) the unit changed
  no `conftest.py`, support file or runner configuration file (`tdd.test_support_globs`, `tdd.runner_config_files`, and a
  `conftest.py`, `pytest.ini`, `pyproject.toml`, `setup.cfg` or `tox.ini` in any directory, a rename counting at its old
  path), no file that sets up the interpreter or the dependencies (`sitecustomize.py`, `usercustomize.py`, `noxfile.py`,
  `setup.py`, `requirements*.txt`, `constraints*.txt`, `Pipfile`, `poetry.lock`, `uv.lock`, `pdm.lock`), and no Python
  module of the tests tree that defines no test (an `__init__.py`, a helper), whether or not the file holds a skip; and
  (4) **the unit changed the test file only in places that cannot change why a test skips**: a comment line or a blank
  line; a line inside the body of a test (a new one too), beyond the statements that can skip that test (its decorators, its signature and the body up to its last skip or its last `raise` stay as they were, and a body that mentions `getfixturevalue` stays whole); a `@pytest.mark.<name>` that is not `skip`, `skipif`, `xfail`, `usefixtures` or `parametrize`, added to or removed from a test (any other decorator of any test is a change); or a whole new `import` line of the standard library that binds a name the file did not use before (not a relative import, not a name that pytest reads off a module such as `pytestmark` or `setup_module`, not a name the file has as a parameter, a fixture or a string). The lists of (2) name what decides a skip, and a review kept finding one more way to
  change it that they miss (a string condition that names a flag, `self.FLAG`, a statement at module level that sets a
  value); (4) is the check that does not need the list: any other changed line, a flag, a helper, a fixture, a class
  attribute, a docstring, a statement at module level, a name added to an `import` line that was there, keeps the
  finding, even when it looks unrelated. **Not told apart**: production code the unit changed, a module the file imports that the unit did not change (an added import is allowed only from the standard library), run-time or import-time state that another test sets (its body, decorator or default values), a changed sibling test module the file imports, and dynamic forms and plugins that read test names (`exec`, `getattr`, `importlib`, `globals()`, a plugin such as test dependencies); the tests were skipped at the base too, but the reason may have changed. If no base report
  with statuses can be had, the finding stays and the step note says `no base report with statuses: <why>` (a failed
  base run is not repeated in the round, and the first line of a checkout's error is in the note). Two answers:
  - `accept` says that you ran these tests where they can run, or that you know they pass there. It holds for this
    content of the file and this list of skipped ids: an edit of the file, or another set of skipped tests, asks again.
  - `reject: <reason>` stops the unit with `skipped_tests_rejected` ([7.3.4](#734-escalated-with-skipped_tests_rejected)).
    A `WHEN … THEN …` is not asked for and makes no fix: a fix unit cannot change test files.

  Only a person answers this hold. The delegate does not (no call is made, the question is escalated), and an answer
  that an agent wrote (`by: agent`, `delegate` or `clarifier`; `clarifier.answer_by_agents` lets an agent write one)
  is not in force: the harness records `human.void` for it and asks the hold again. A skip that the unit added or
  changed stays a major finding, as before, and so does a test that ran at the base. Limits of the rule: it compares
  skip constructs, what they depend on inside the file, and a base report, not behaviour, so the cases under "not told
  apart" above are yours to judge; a
  file that is new, renamed or unreadable, and a test that did not exist at the base, stay a finding; only Python test
  ids are compared. Your accept is the statement that none of these applies. When an agent wrote `questions.md` by
  hand without `l4 questions`, the answer is read as a person's (the actor detection of L4-QMD-009 decides who
  answered); the rule that only a person answers rests on it.
- A hold `UI criterion C-… has no end-to-end test; see the generated UI tests table` (harness 0.4.43 and later) says
  that step 5 could not give a UI criterion an end-to-end test that fails at the merge base and passes at head. The hold
  names no status, so it keeps the same id in every round; the question's context gives the status of this round
  (`fails_at_head`, `not_testable`, `uncollectable`, …) and the reason of the writer, and the generated UI tests table of
  `verification.md` has the row. Answer `accept` when the criterion needs no end-to-end test (for example a unit test
  covers it). An accept lasts: while the criterion's text and the files of its tracing tests stay as they were, step 5
  does not call the writer again for that criterion, raises no new hold, and records `verify.generated` with
  `status: waived`; the minor finding of the gap stays and says `waived by Q-…`. An `accept` of the criterion's own
  verdict question also waives it, as long as the criterion text is the same. The waiver ends when the criterion text
  changes, when a file of its tracing tests changes (for the accept of a hold), after a `human.void` or a later `reject`
  of the criterion or of any of its holds (also one a fix unit consumed); a failing tracing test only stops it for that
  round. A `reject` fails the unit as for any hold. An accept given before 0.4.43 has no binding to the files: it ends
  only by a reject, a void or a failing tracing test. One risk: an accept given on `fails_at_head` stays in force when
  later UI changes do not touch the tracing tests. To ask again, change the criterion's text, or `reject` and fix.
  From 0.4.56 a UI criterion that a discriminating test of step 4 covers (a test whose red proof a run showed, or an
  audit, repaired, people's or chore's test; not a pass-to-pass test and not a red record that no run proved) and that
  the writer calls `not_testable` raises no hold (the hold comes back after the judge when it rejects the covering test and a pass-to-pass test, or a red record that no run proved, would still pass the criterion): its row of the generated UI tests table keeps `not_testable` and the
  writer's reason and says `covered by step 4: <tests>; a note, not a hold`, `verify.generated` carries `covered_by`, and
  no fix unit is made for its gap. The note does not pass the criterion: the judge still has to pass it with an adequate
  test, and a covering test it calls inadequate leaves the criterion `needs_human`, asked through its own question. Every
  other status (`fails_at_head`, `uncollectable`, `writer_failed`, …) keeps the hold. From 0.4.56 the writer is also
  shown the suite's `e2e/conftest.py` and the other helper modules under `e2e/` as they are at the merge base (at most six files and 20,000 characters, the first 20 of the rest named; step 5's note says how many; when `e2e/` is a package the writer is told to import helpers as `from e2e.conftest import ...`), so a generated test can use the
  suite's own sign-in helper and fixtures.
  From 0.4.60 the question of a UI hold whose generated test was not accepted has a `### Harness notes` subsection:
  why the test failed at the head (when it did) and the test's code, numbered, at most 200 lines and 6,000 characters (a longer test ends with `… (cut: N more lines)`);
  `verification.md` shows the same under `## Generated UI tests that were not accepted`. Read them before you answer:
  when the test starts from something the product does not have (a session set up another way, a route the app does
  not serve, a mock that lacks what the app reads), its failure says nothing about the product: judge the criterion on
  the product's code and its other tests, `accept` when they show it holds, and when the product is wrong `reject` with
  a `WHEN … THEN …`. The test file is not in the tree, so cite the product's code, not the test. When you reject a
  criterion and its UI hold in the same round, the fix unit gets one task for both (one scenario when both reasons end
  with the same sentence).
  From 0.4.60 a UI criterion that the unit did not change (its scenario word for word the base spec's, its tests the
  base's files, passing as `pass_to_pass`, and never rejected) is not held: its row of the generated UI tests table
  says `carried from the base`, and the judge still has to pass it. A test whose file the harness cannot place with
  certainty (a module name that two roots share, a TypeScript test beside a Python module of its stem, or two files that
  could hold it) keeps the hold.
  From 0.4.62, the carry also takes two cases that kept the hold before. A follow-up reads its merged parent's scenarios
  at the wording the base spec holds now: a parent scenario that a later change reworded is the base's text for the
  family, so it is unchanged on the base, and a person's earlier accept of its criterion verdict is asked once more
  because it was bound to the old text (a scenario the follow-up restates in its own delta keeps its own text and is
  not carried; a requirement or scenario that was renamed or removed keeps the parent's text and its hold). And a test
  file that the unit changed does not keep the hold when the unit only added whole new tests to it: the row says `the
  unit only added tests to <file>`. That needs git to show no deleted line and no mode change, step 1 to have run the
  file at its base version (it lists the file in `reverted` of `verify.base_tests`, every tracing test of the file
  passed in that run, and none is among `failing`, `not_run` or `flaky`), every old test's block to be the base's text,
  and nothing outside the tests to differ. A new JavaScript or TypeScript test must be exactly one plain `it(` or
  `test(` statement on its own lines (a string title, a function literal with at most one parameter and no default
  value, an optional timeout number); a new import, hook, constant, `describe` wrapper, `vi.mock` or decorator, a
  statement on the same line as the test, `.only`, `.skip` or `.each`, arguments that run code when the file is
  collected, a Python test with a default value or a computed annotation, a changed coding declaration or shebang, a
  new test with an old test's title, a template-literal title that the report names differently, a file whose
  brackets the scanner cannot close and a test file of another language keep the hold. A follow-up whose repository
  has no `origin/<base>` ref reads no base wording and keeps the parent's text. A new test that changes shared state in a way that
  passes both runs, or a `vi.mock` written inside the new test's body, is seen only by those two runs.
- A criterion question whose `Why:` starts `uncovered: the judge passed it, and only the per-test cap left it uncovered`
  (harness 0.4.21 and later): the judge passed the criterion, and the only tests that trace it trace more criteria
  than `verifier.max_criteria_per_test`, so they are not evidence. The reason names the test with the fewest criteria and
  says whether it traces more than the judge can make count (more than half of the unit, or more than three times the
  cap) or the judge did not confirm it for this criterion. Read the test the question names. Answer `accept` when it
  checks this criterion as its scenario says; else answer `reject`. A `reject` fails the criterion and starts a fix
  round, whose unit writes a test of this criterion with at most that many ids; the named test itself is frozen.
- A criterion question whose `Why:` ends `its evidence was split over parts 1 and 2 of the diff: …` (harness 0.4.21
  and later): the diff was judged in parts, and the files of this criterion lay in several of them, so no part could
  confirm it alone. The text says whether a follow-up call judged those files together and what it answered
  (`answered pass`, `insufficient_evidence`, `fail`), or why none was made (the files do not fit in one part together,
  or the round's follow-up calls were used), or that the call gave no usable answer, so the parts' verdict stands. Read
  the files in `verification.md` under `Files by part` and answer as for any criterion; when the call did not run, the
  verdict rests on parts that each saw only some of the code.
- Before you reject, make sure that the criterion id is the one that you mean. `verification.md` shows which
  requirement each id is.
- A finding `task <key> is ticked as already satisfied, but its text is not done` (harness 0.4.8 and later): the
  harness ticked the task without a change of its own, and the judge did not see its text done. Read the task in
  `tasks.md`, then the code and documents. If the work is there (the judge did not see it, for example it is in code
  that the diff does not show), `accept` and say where it is. If not, `reject` with a `WHEN … THEN …` sentence that
  states what the task asks. The fix unit then does it. On 0.4.8 and 0.4.9, when the unit has more than one
  requirement, the reject escalates the unit (`no finding of this round can be converted into a fix task`); move the
  pin to 0.4.10 or later, then `l4 retry`.
- Answer all open verdict questions. The unit moves only when all of them have an answer. `l4 plan` then shows
  `verdicts answered: Q-NNN`.

**A harness question: a check L4 could not decide** (`- **Kind:** harness`; the title reads `Task <k>: the
<pre-satisfied | run (b) zero-value | test-at-red> check could not decide`):

- It means the **agent was not charged**. L4 ran a check on the agent's tests (the zero-value run, the base run, or the
  run at the red commit), the check did not run the tests (for example a module failed to import in the varied code,
  and pytest ran no test), and a run that cannot decide is not a failure of the agent. No attempt was used, no
  profile escalated, and the step's changes were discarded.
- From 0.4.54 the pre-satisfied check also asks this question in a project whose tests are not Python. When a task's new
  tests already pass at head, because an earlier task of the unit built what they test, the zero-value run cannot vary
  them (it varies Python files only). The reason then says `<file> is not a Python file` and ends with what the base run
  saw. `the base run: every new test passes against the unit base code too` means the tests pass with the unit's code
  put back: read them before you `accept`, because a test that checks nothing passes there too. Before 0.4.54 such a
  task failed every red attempt with `no project source module is imported by those tests`.
- From 0.4.57 the base run removes, for its run, the test files that the unit added and that hold none of the step's
  new tests. It also has its own limit: twice the step's test run, or the step's test run plus one test's limit
  (`gates.test_timeout`), whichever is longer, at least 300 s and at most `gates.timeout`. The reason
  `timed out after <n>s: the base run's own limit (...)` means that the base run did not finish in that limit. A
  larger `gates.timeout` does not help when the step's test run set the limit. Read what the run removed and kept:
  `l4 status --unit <unit> --events --type base_run.scope` (`aside`, `kept`, `timeout_s`). When `unscoped` is not
  empty, the run removed nothing, and the text says why. A new test of the step that does not let its process exit
  against the unit base code (for example, a test that opens servers and closes them only when the code works) still
  stops the run. Answer `retry: <note>` and ask in the note that the test closes what it opens.
- From 0.4.57 the lint and type gates of a red step run before the zero-value run, the base run and run (b). A step
  that fails one of them fails the attempt there, and L4 does not ask this question for it.
- Read the cause. `l4 status --unit <unit>` prints `Cause: Q-NNN: <title> (<reason>)` and `Next:` with both answers.
  The ledger holds the evidence: `l4 status --unit <unit> --events --type check.inconclusive` (the reason, the runs
  that were made, the functions that were kept real, and the `excerpt` of the failing run in `gate.finished`).
- Answer with the command, and start the answer with one of two words:
  - `l4 questions answer Q-NNN --unit <unit> --text "retry: <note>"` runs the check again. Use it after you upgraded L4
    (`l4 upgrade`) or fixed the cause. The saved patch is deleted, an agent step runs, and the note reaches it as an answer.
  - `l4 questions answer Q-NNN --unit <unit> --text "accept: <why>"` takes the claim on the evidence of the real run, for
    exactly the step you were shown. The question's Context lists every path the step changes, the source of each test it
    names and the diff of every changed path (redacted, at most 40 lines each; a cut says that the cut lines are replayed too and
    where the whole patch is); read all of it. The step's changes are saved on the unit branch as `<unit folder>/.l4/held/<task>-<check>.patch`
    (L4-IMP-065). The next run starts **no agent** for that step: it applies the saved patch (checking its digest first),
    runs the guards, the gates and the same checks an agent's changes get, and when the check is inconclusive again for the
    tests it named, they count; the ledger records `held.replayed` and `via: human_override` (`agent_override` for an
    agent's answer) with the question and the digest of your answer, and the step's commit deletes the patch. If the patch
    is missing, its digest differs or it no longer applies (the branch moved), there is no override: a new question says
    why. The accept takes effect only through that replay: if the replay fails a gate (it counts as an attempt) or the check refutes a
    criterion, the accept is used up, and a later step of the task that meets the same inconclusive check is held again with a
    new question that shows the new step; the agent is told that the earlier accept covers nothing now. A reopened task drops
    every earlier accept. If the saved patch cannot be replayed (missing, changed, no longer applies), the new question has
    `saved: false` and offers only `retry`: an `accept` to it gives no override. A replay commits exactly its saved patch: what a test or the
    setup writes while the replayed step's gates run (a new path, or a rewrite of a patched file) is put back after each gate run and
    recorded as `held.replay_restored`. A very large
    step is saved whole; the question then lists the paths and the patch path instead of the diffs.
    A check that now shows a criterion not to discriminate still fails the attempt. The verifier and the judge see that
    the claim was accepted. A question that 0.4.16 raised has no saved patch: its accept works as before (one more agent
    step that must write the same tests).
  - `l4 questions accept` is refused for this kind, and so is an answer that starts with another word. A `dismissed`
    Status reads as `retry`.
- Only a person answers, unless `clarifier.answer_by_agents` is `true` on the base branch. The clarifier never takes
  a harness question. While it is open, `l4 plan` says `harness check inconclusive: Q-NNN`, and a delivery plan waits
  for the unit without starting the next run.

**A repair proposal: an edit of the unit's own failing test** (`- **Kind:** harness`, check `repair`; the title reads `Task
<k>: a repair of the unit's own failing tests waits for a person`):

- It means a new test of the unit raised an error of its own (a wrong call, a bad argument) before any check, and L4 had
  an agent edit that test and nothing else. The edit passed the structural rules, the gate the test failed in and the
  proofs, and it is **not committed**: it is saved on the unit branch and waits for you. No attempt was used.
- A repair is a person's decision. No agent or delegate answer applies it: the delegate escalates the question without a
  call, `l4 questions` refuses an agent whatever `clarifier.answer_by_agents` says, and an `accept` recorded by an agent or
  the delegate is ignored once (`held.accept_ignored`), after which the step runs again and a new proposal is raised.
- Read the Context: each repaired test with its failure, the gate run that passed it, how it was proved, and the diff of every
  file the edit changes. The checks are a filter that keeps bad proposals away from you, not a guarantee: check that the new
  line still checks what the test is for. A proposal whose file holds hidden or reordering characters (a control, a soft
  hyphen, a variation selector, a line separator, a bidirectional or zero-width character, a space other than the plain
  one) or text that the question would redact (a secret, an agent field) is never offered, and neither is one whose question
  would show a redaction mark: a repair question shows nothing redacted. Nor is an edit offered that has a line (a changed
  or context line of its patch) longer than the question shows (400 characters): the question never cuts a line of a repair.
  The attempt fails and says which file and what was found. Every line the question shows spells such a character as an
  escape (`\x0d`, `\u00ad`; in a line that has one, a backslash is doubled, so `\\x0c` is the four characters and `\x0c` a
  form feed) and is cut once at most. Letters that only look alike
  (a Cyrillic `е` for a Latin `e`) are shown as they are and are not refused, so read the identifiers in the diff.
- If the agent declared a suppression comment for the edit (`# noqa: E501`), the Context lists it (file, line, rule, reason).
  Accepting the edit keeps that declaration, so the verifier does not report the comment as undeclared; it does not carry
  the agent's notes.
  - `l4 questions answer Q-NNN --unit <unit> --text "accept: <why>"` applies exactly this edit. The next run starts no
    agent: it applies the saved patch, runs the structural rules, the gate and the proofs again, compares the files with the
    blobs recorded in the question and commits the edit with `L4-TDD: exempt`. If a file changed after you read it (another
    commit touched it), the attempt fails and the accept is used up; the next attempt is an agent's and raises a new question.
  - `l4 questions answer Q-NNN --unit <unit> --text "retry: <note>"` drops the saved edit and asks the agent again with
    your note.
- The verifier accepts the repaired test only as the edit you accepted; a commit that differs from it is a blocker.

**The harness does not read these:**

- An answer with the Status `open`. The log tells you: `Q-NNN has an answer but its Status is still open`.
- A Status word that the harness does not know, for example `accept`. It reads as `open`. The only message is the
  warning `<Q>: unknown status <text>`.
- The Status column of the index table. The harness writes that table.
- An `answered` with no text, or an `accepted` with no suggestion.
- A verdict answer that does not start with `accept` or `reject`.
- A harness answer that does not start with `accept` or `retry`: the plan says `harness answer must start with accept
  or retry: Q-NNN`.
- Answers on `<base>`, and comments on the PR.

### 7.2 `halted`

A breaker stopped the unit during `implementing` or `fixing`. A secret in the outgoing commits can halt a unit in
`verifying` and `verified` also. Read the cause (section 4). Then find it in this table.

| The cause starts with | Code | Cause | What to do before you retry |
|---|---|---|---|
| `task <k>: max_task_attempts (<n>) reached in <red\|green\|single>; last failure: …` or, when two or more profiles ran the step, `task <k>: max_task_attempts (<n>) reached in <phase> on <p1> (<f1>), <p2> (<f2>); last failure: …` | `max_task_attempts` | The agent failed the same step `<n>` times (`implementer.max_task_attempts`, default 3). With a chain of profiles, each profile has its own count, and the detail names the profiles in the order that they ran. When a later profile exists and a move to it was refused, the detail has `; no later profile can take it (<reason>)` before `; last failure:`: read the reason (a cooling profile, a spent one, or none usable). From 0.4.58, when a green attempt of that phase in this run passed every test and failed only its lint or type gates, the detail has `; nearest: attempt <n> (<profile>) passed every test and failed only its lint or type gates` right after the phase. That attempt was the nearest to done: read its reason (`l4 status --unit <unit> --events --type task.attempt_failed`, the row with `near_pass: true`). | Read the last failure. Correct its cause: an unclear task or spec, a test environment problem, or a gate configuration. Push the correction to `<branch>`. Write the `--reason` of `l4 retry` for the implementer of that task: it reads the reason as a note (see the NOTE on escalation below). |
| ``task <k> cannot be selected: its checkbox is not an empty `[ ]` `` or `task <k> of <name>-fix-<n> cannot be selected: …` | `unselectable_task` | The checkbox of the task in `tasks.md` is not `- [ ]`. | Correct the checkbox on `<branch>`: in `tasks.md`, or for a fix unit in `<unit folder>-fix-<n>/tasks.md`. |
| `the test gate cannot run at the base: …`, `tests do not collect at the base: …` or `the test gate cannot run at the red checkpoint: …` | `baseline_failed` | The test command does not run, or finds no tests, before the agent starts. | Set `gates.test.command` in `.l4/config.yaml` on `<base>`. Correct the code and the test setup on `<branch>`. If you corrected them on `<base>`, merge `<base>` into `<branch>` ([7.7](#77-base-merge-conflict)). |
| `secret in the outgoing commits, push blocked: <path> (<kind>)` | `secret_in_push` | The commits of the run contain a secret. | Remove the source of the secret at `<path>`. Push the correction. |
| `task <k>: a gate run put a symbolic link at <path>[, …] (on the path of a file the harness restores); …` | `planted_link` | A test run replaced a directory or a file of the worktree with a symbolic link. The harness removed the link, wrote nothing through it, discarded the attempt and halted the unit. | Read `breaker.tripped` in the run ledger: `links` names each link and where it pointed (`points_to`). Find the test that makes links in the worktree and have it make them under its own temporary directory (`tmp_path`). Push the correction. |
| `<unit> is fixing but no fix unit is open`, or `the fix unit <x> is not a fix unit of <unit>` | `fix_records` | The fix records do not agree. | Report it as a harness defect. |

> **CAUTION:** If you do not correct the cause, the unit halts again in the next run.

> **NOTE:** For a secret, the run discards its commits that were not pushed. The commits hold the secret. The run then
> pushes the halt alone, with no code. The remote branch gets no commit with the secret from this run. If the secret
> comes from the agent, it can come back.

> **NOTE:** After `planted_link`, the worktree is clean: the link is gone, the files the harness restores hold their
> content from before the test run, and nothing was written outside the worktree. The halt is a stop for a person, not
> an attempt to retry: the agent's test or code did something a test never needs. A harness restore that fails without a
> link (`restore failed`) only fails the attempt, and the agent is told in the next prompt.

> **NOTE:** A fix task that is a chore for a browser-test finding runs the build and the browser tests (from 0.4.45). The
> finding is `e2e gate failed`, or `new tests failed` / `new tests errored` for tests that the failed round recorded under
> the e2e gate (its `verdict.json` has the new `failures` map: for each failing test the gate, `test` or `e2e`, the kind,
> such as `assertion` or `error`, and the first line of its message). After the unit's test gate, the chore runs
> `gates.build` (when configured) and the e2e gate. The attempt fails when the e2e gate does not pass (for `e2e gate
> failed`, judged whole), when a test of the finding is missing or does not pass, when a browser test that passed in the
> parent round fails now, when the build fails (`gates.build failed before the e2e gate: …`), or when the server is not
> ready (`the e2e server was not ready (see <log>)`, with the end of the log). The files that the build and the browser
> run write are not committed. A browser test that errors before any check (kind `error` under the gate `e2e`) cannot be
> repaired by a fix task, because a fix task may not change tests: its attempts fail, and the unit halts on
> `max_task_attempts`. A person corrects the test on `<branch>`, then retries ([8](#8-how-to-retry-something)). From
> 0.4.59 such a test is usually met earlier, in the green step of the task that wrote it, where the task can still be
> unfrozen (see the NOTE on browser tests of a task below).

> **NOTE:** From 0.4.59, the green step of a task whose red commit added browser tests (or changed their definition) runs
> them, so a wrong browser test is met where the task can still be unfrozen and fixed, not first at verification.
> The browser tests of a task are the Python tests under the e2e test directory that the red commit added, read from git,
> so a red that a later run resumes counts the same. When `gates.e2e` is configured and the task has such tests, its green
> step runs `gates.build` (when configured) and then the e2e gate (`e2e-task`), last: after the test gate, the static
> gates and any held check, and before the commit. A red step that commits a red never runs it; a red step that finishes
> a task as already satisfied runs it before its commit.
>
> - **What refuses the attempt.** Only a failure that the e2e run itself shows: one of the task's browser tests failed
>   or errored (`the task's browser tests do not pass: <ids>`, with their failure text in the next prompt), a module of
>   the task that pytest could not collect, a gate that timed out or left no readable report, a failed build
>   (`gates.build failed before the e2e gate: …`) or a server that is not ready. The other tests of the e2e report and the
>   gate's exit code are not judged at the step; verification step 3 judges the whole gate.
> - **Tests the report does not show** (not collected, a name that cannot be mapped, a skipped test, a test that a
>   person's answer removed) do not block the step. The ledger records `e2e.task_tests_unseen` and the run log says so;
>   verification step 3 runs them as before.
> - **A skipped run.** The run is skipped, and no build or e2e run is paid for, when the e2e gate cannot tell the task's
>   browser tests from the rest of its directory: the e2e command selects tests with `-m` or `-k`, or the e2e directory is
>   shared with the unit gate's tests. The ledger records `e2e.task_run_skipped` with the reason; step 3 runs them.
> - **A git read failure** while the harness reads the task's browser tests gives no tests for that step, the ledger event
>   `e2e.task_tests_unread` and a warning. It does not fail the step.
> - **The deadline.** The cap of the run's deadline for a green step grows by 3 × `gates.timeout` only for a step that
>   runs this check. A green attempt of such a task costs one build and one e2e run, each bounded by `gates.timeout`; a
>   task without browser tests costs nothing more.
> - **Frozen or not.** When `tdd.test_globs` covers the e2e directory, the browser tests are frozen like the other red
>   tests: a wrong one is a technical question whose first option is the edit. Otherwise the green prompt says they are
>   not frozen and a wrong one may be corrected.

> **NOTE:** From 0.4.60, a test chore (a feedback item of kind `tests`, a rejected coverage hold) counts the browser
> tests it writes. When `gates.e2e` is configured and the step added a Python browser test under the e2e test
> directory (or changed one's own definition), the chore runs `gates.build` (when configured) and the e2e gate
> (`e2e-test-chore`) after its test gate. A browser test counts as added when the e2e report shows it passed; one that
> fails refuses the attempt with its failure text; one the report does not show does not count
> (`e2e.task_tests_unseen`, `phase: single`).
>
> - **`no tests added: …`** now says what each gate found: the test gate, then the e2e gate (not configured, no browser
>   test written, the run skipped and why, or the browser tests its report did not show passing). Read it before you
>   answer anything: a browser test that the unit gate cannot see is now counted only through the e2e gate.
> - **A cited criterion.** When the chore's task cites a criterion and its only new tests are browser tests, the chore
>   is held with a harness question: the discrimination runs use the unit gate, which cannot run browser tests, so a
>   person (or an allowed agent) decides whether they look at the answer.
> - **A retake.** A test chore may not edit the test files that an earlier take of the same item added: they are
>   existing test files, and an edit is put back (`guard.test_tamper`). Its prompt and its questions say so. When the
>   verifier judged the item not addressed because such a test misses a check, the chore adds the check as new tests in
>   a new test file. A retake whose only change is such an edit is not done: the attempt fails and names the file the
>   edit was put back from (it is no longer ticked as already done). If you would rather change the earlier test,
>   commit the change on `<branch>` yourself and answer the question.
> - **A chore that mixes unit and browser tests.** The discrimination runs use the unit gate only, so a browser test that
>   the chore keeps next to a unit test that discriminates is not itself discriminated: the browser test goes along
>   with the unit test's outcome. And a kept browser file that no e2e report showed passing (unseen) is still committed
>   when another test of the chore counts: only a chore with no counted test fails on it.
> - **`tdd.test_globs`.** A browser test file that no test glob matches is not a test file for a test chore: changing one
>   fails the attempt (`a test chore may add tests only: it changed non-test files: …`). The default globs cover `e2e/`.

> **NOTE:** From 0.4.59, a fix task carries the failure text of the tests it is about. Verification records, for the
> first 20 failing tests of each gate, a redacted `excerpt` (at most 8 lines and 600 characters) in the `failures` map of
> `verdict.json`. A fix task whose findings name failing tests gets a block of them (8 tests and 6,000 characters at
> most, the rest counted) in the fix unit's `proposal.md` (OpenSpec) or `design.md` (Kiro), never in `tasks.md`, in
> the first prompt of its chore, and in the questions of the chore. A question that the harness raises for a fix chore, or
> after a failed attempt, keeps these harness notes in a `### Harness notes` subsection between `### Options` and
> `### Answer`. The subsection is not part of the Context or the Options, so an answer cannot use what it says to unfreeze
> a file: what a question names is judged against its title, Context and Options only. An answer text that holds the
> heading is refused as structure.

> **NOTE:** A fix chore whose only edit was put back by a guard fails its attempt with `nothing changed: the guard put back
> every edit (<paths>)` (from 0.4.45). Before, it was ticked done in a commit of `tasks.md` and the ledger alone. Any guard
> counts (the test-path freeze, a protected path, a runner configuration). A chore for a CI job still commits the put-back
> chore, and a retaken feedback chore is still `already-done`. A `new tests failed` finding for the same failures as a
> failed gate finding is one fix task, not two.

> **NOTE:** A configuration file that the harness put back is not a halt. The step's `guard.violation` has
> `rule: "gate configuration"` or `"runner configuration"`, the `path` and the `sections` that changed, and the whole file
> went back to the step's base (a dependency added in the same file must be written again). To allow the change for one
> task, write a `[config]` tag (gate configuration) or a `[test-infra]` tag (gate and runner configuration) in the task
> title, or answer a question of the task with an answer that names the file (`task.config_opened` records it). Runner
> configuration is never allowed in green. Adding a pytest marker needs none of this.

> **NOTE:** A path under `odd.forbidden_paths` that a step wrote is removed, and `guard.violation` names the glob as
> `rule`. From 0.4.40 the next attempt's prompt says that no step may write it and no answer lifts that, and that a task
> which needs it is reported blocked with a technical question naming the path. The harness note on that question names
> the path, the glob and the two fixes (you commit the path on the unit branch, or you set `odd.forbidden_paths` on
> `<base>` to an explicit list without the glob), and then you answer with `l4 questions answer`. It does not offer to
> unfreeze a test. A question that only mentions an existing forbidden file keeps the unfreeze note.

> **NOTE:** A documentation path that a test glob covers (0.4.44: `docs/x/fixtures/a.json` under the default
> `**/fixtures/**`) that green wrote is put back by the test-path freeze (`rule: "test path freeze"`), or removed as a new
> support file. The next attempt's prompt used to say "Tests belong in the red step", which is wrong for documentation. Now
> it says that a test glob covers the path, that no agent step after red may write it, to report the task blocked with a
> technical question naming the path, and that a person must tag the task `[test-infra]` or leave the glob out of the
> `tdd` globs on `<base>`. `l4 yolo check` warned about the task before the run (`test_path`, [7.8](#78-rejected-unit-exit-14)).
> A restore of an ordinary test path, of source code under `docs/` or of a fix chore keeps its old text.

> **NOTE:** A Python file (`.py`, `.pyi`) that a step wrote with a coding cookie that names another encoding is put back (a new file is removed), and the attempt fails with `Python files must stay UTF-8` (from 0.4.45). Python honours `# coding: utf-7` where the harness and the judge read UTF-8 and see a comment, so code could hide behind it. You see `guard.violation` with `rule: "python encoding"`, the `path` and a `why` (`it declares the encoding <encoding>`, or `line 1 or 2 is unreadable` for a comment or blank line longer than 64 KiB, or `the harness cannot read the file` for a file it cannot open, or a link and the file it ends at), and the next attempt's prompt carries the advice. The verifier has a row of the same name: it makes one blocker, `a Python file declares a non-UTF-8 encoding: <path>: <encoding>[, ...]`, that lists every Python file the unit's commits add or change, yours included (five, then `(+N more)`), and a changed Python-named link that it cannot check is a row of it too: `<link>: link that cannot be checked`, when the link ends at no regular file of the repository, its target was deleted or renamed (case only too), several files match its target when case is ignored, or only a link on its way changed. To fix it, convert the file to UTF-8 and remove the coding cookie, or make the link end at a regular file. A file that already declared another encoding on `<base>` must be converted there before a unit can change it: a step that changes it is put back and a commit that changes it is a blocker. A `utf-8` or `ascii` cookie or a byte-order mark is fine, and so is a file that is not Python. A file that a gate run writes is checked only by the verifier row. A file name that is not UTF-8 (possible on Linux) is shown with `\xNN` for each byte that is not, in the guard event, the blocker and, from 0.4.46, in every other ledger event that carries a path: before, such a name could make the ledger write raise `UnicodeEncodeError` and stop the step, and now the ledger line is written and the path reads back as `\xNN` text.

> **NOTE:** A push that changes the unit folder (the spec or `tasks.md`) sends a halted unit to `implementing` at the
> next run ([7.14](#714-change-the-spec-of-a-unit-that-has-a-branch)). A push that changes only other files does not
> move the unit. The log then shows `halted; a person pushed after the halt: add the label l4:retry or run l4 retry`.

> **NOTE:** The harness repairs the result object of an agent step before it validates it. A result with a missing
> `summary`, a wrong `status` (for example the name of the phase), a text that is too long or a field that the harness
> derives (`phase`, `task_ids`, `files_changed`, `tests_added`) no longer fails an attempt. The log then has the line
> `L4 repaired the result (…)` ([4.2](#42-read-the-ci-log-of-the-run-that-stopped-the-unit)). An attempt fails for its
> result only when the agent delivered no result object: the reason is
> `the agent's result is invalid: no result was delivered (…)`. A `blocked` result with no question is not a failed
> attempt: it raises one question made from its summary, as before. The gates still judge the work, so a step that
> changed nothing fails with its own reason, for example `no tests added`.

> **NOTE:** A green step can stop on a frozen test-support file, for example `conftest.py`. The question then has the
> first option ``Edit `conftest.py`: …``. Answer it with `l4 questions accept Q-NNN --unit <unit>` (Status `accepted`),
> or with an answer that names the file. The next green step may change that file. An ignore file such as `.gitignore`
> is never unfrozen. A task whose own reviewed text names a Python support file needs no answer.
>
> **NOTE:** A green step can also stop on an existing test that the red step did not touch, because the task changes
> what that test asserts (for example `isinstance(captured[-1], Exporter)` must become `captured[-1]._inner`). The
> harness puts such a file back (`guard.test_tamper`, rule `test path freeze`) unless a person's answer names it. A
> technical question whose first option is ``Edit `<that test>`: …`` and whose text names the file is opened by
> `l4 questions accept Q-NNN --unit <unit>` (`l4 questions show` says "unfreezes the pre-existing test"). The red tests of
> the task stay frozen.
>
> **NOTE:** To avoid that question, name the test in the task, so that the red step changes it and the green step does not
> have to. Write it in the task's text in backticks as `path::name`, for example ``Change `src/api/codes.test.ts::the
> registry holds exactly the codes` to expect the 22 codes.`` (a Python test: `tests/test_codes.py::test_total`; from 0.4.43
> also a test of another language). The path must be a tracked test file that matches `tdd.test_globs`. The name is the name
> that the test report prints for the test, without the file: it must be the whole name or the end of it after ` > ` (the
> `describe` path of Vitest and Jest), and exactly one test of that file may match. The text must be one a person reviewed
> (an activated plan, or the same text on the base branch). The red step then changes the test's own lines in place.
> The changed test must fail at red, by an assertion or `NotImplementedError` and not by a hang or an error of another
> kind; a test that still passes, or that red deleted or renamed, fails the attempt (`a test the task names was changed
> but does not fail at red: <id>` or `red broke existing tests`). A changed named test is not a new test: the task still
> needs a new one (`no new test: the test the task names does not count as a new test: …`), and it never ends as already
> satisfied. A name that opened nothing (`no test of that name in the base report`, `more than one test matches`,
> `the lines of the test are not found` for a test a `.each` generates; a Go test cannot be named) is listed in the red
> prompt and recorded as `named_tests.kept`; the test then stays frozen. From 0.4.47 a change of the test's file outside
> every test also counts (a constant such as `EXPECTED_CODES` above the `test(...)` call, a fixture or a helper of that
> file), when the named test then fails at red; a test whose expected value is in another file is not changed by an edit
> of that file: red must change the test or its own file. `named_tests.found` records which tests the text named. The task text that only
> names the file (``Change `src/api/codes.test.ts` …``) opens nothing: green never opens a pre-existing test file by text.
> The ledger records `tests.superseded` with `reason: named_by_task`, and the judge sees the lines of the test at the
> base and at head.

> **NOTE:** Escalation along the chain `roles.implementer`. When the chain has two or more profiles, a task phase that
> one profile fails `implementer.escalate_after` times (default 2) goes to the next usable profile. The new profile
> starts in a fresh session and reads the reasons of the earlier failures. Each profile has its own count of failed
> attempts. A profile that has a later usable profile gets `escalate_after` failures. The last profile gets
> `implementer.max_task_attempts`. The unit halts when the last profile has used them. A move goes by profile, not by
> adapter or vendor: two OpenCode Go models, for example `opencode-go/deepseek-v4.1-flash` and
> `opencode-go/glm-5.3-flash`, are two steps. The task keeps the new profile for its later phases. The next task starts
> on the first profile again. A limit, a stall that is a limit (an idle stop or the 30 minute limit, once per task, with a later profile that can take the step: [4.6](#46-is-the-job-stuck)), a question and a `blocked` result do not count as failed attempts. The harness
> does not move a task to a profile when no judge of another vendor would be left. Then the log has
> `no later profile can take it (<reason>)` and the task stays on its profile. From 0.4.40 every phase moves: red, green
> and `single` (a chore), and the tasks of a fix unit and of a follow-up unit move like those of the unit's own loop. The
> next task of a fix unit starts on the first profile again, and a limit on the moved profile cools that profile only.
> Set `implementer.escalate_after: 0` to turn escalation off: each profile then keeps all its attempts and the unit
> halts as in 0.4.3. `l4 doctor` (CFG-009) warns when the key is not below `max_task_attempts`, or when two profiles run
> the same model. The key needs harness 0.4.4: move the pin first, because the config schema is strict.
>
> A move skips a profile that has no attempt left: a profile that failed the phase of the task `max_task_attempts`
> times in the task's window is *spent*, and the selection refuses it (`spent: <n> failed attempts of <phase> of task
> <k> (implementer.max_task_attempts <m>)` in the `skipped` list of `availability.selected`). A move also passes over a
> profile that has itself failed `implementer.escalate_after` times (`used its share: …` in the same list) while a later
> profile can take the step, so the unit does not halt on a profile with a later profile left; when nothing after it
> can, that profile takes the step and keeps its attempts. When no later profile can take the step, the halt detail
> says so before the last failure (`; no later profile can take it (<reason>)`), and the step keeps the profile it is
> on up to `max_task_attempts`.

Retry the unit with the command or with the label. Both give the unit new task attempts. You run the command from a
clone on `<base>`, and not on the unit branch: [control-loop.md](control-loop.md) tells why, and what a retry keeps.

**The command: `l4 retry`**

> **NOTE:** `l4 retry` writes the commit `chore(<name>): retry [skip ci]` to `<branch>`. It fetches the base branch
> and the unit branches first. It does not check membership. Your push permission on `<branch>` decides.

> **CAUTION:** A CI run never holds the lock of this computer. If a CI run works on the same unit, the push of
> `l4 retry` fails with exit 1 (non-fast-forward). Make sure that no CI run works on the unit.

1. Do the steps of section 5, with the token.
2. Correct the cause.
3. Push the correction.
4. Retry the unit:

   ```sh
   l4 retry --unit <unit> --reason "<why the unit can continue now>"
   ```

   For a unit halted on `max_task_attempts`, the `--reason` is also the implementer's note. Write what the
   implementer must do differently, in at most 300 characters. The implementer of that task reads it in every step,
   until the task is done. A newer note replaces an older note.
5. Make sure that the log has `[l4] retry: <unit> retried: now <phase>`. The phase is `implementing` or `fixing` for
   a halted unit. It is `implementing` also when you changed the spec since the stop. Read the line `note:` of the
   output. `note: the reason goes to the next steps of task <k>` means that the implementer reads the reason.
   `note: the stop names no task, so no implementer step reads the reason` means that it does not (the unit halted on
   another cause). `retry: the reason is longer than 300 characters; the implementer reads the first 300` means that
   the reason was cut. The label `l4:retry`, a spec push and `l4 restart` give no note.
6. Read the last line of the output:
   - `run started on <base>`: a run works on the unit now.
   - `a run is already queued on <base>`: a run starts soon.
   - `start a run with: …`: the forge did not start a run. Do the command in the line.
   - `plan <id> is stopped (<reason>): the unit runs again after: l4 yolo resume <id> --reason TEXT`: the halt also
     stopped a delivery plan that holds the unit, so a run would find nothing to do, and the retry started none. Run
     `l4 yolo resume <id> --reason "<why>"`: the resume starts the run ([12.3](#123-procedure-a-plan-is-stopped)).
7. If you do not want a run now, add `--no-run` to the command. Start a run later (section 6).
8. If the line says `now halted`, do step 4 again after the other `l4` process ends. The log then also has
   `is locked by another run: skipped`.

**The label: `l4:retry`**

> **CAUTION:** The harness reads the label only on an open PR. For a closed PR, use `l4 restart`
> ([7.13](#713-a-pr-closed-without-a-merge-or-a-deleted-unit-branch)). The harness refuses the label of the user of the
> forge token. If the forge token is your personal token, use the command, or ask another member to add the label.

1. Correct the cause.
2. Push the correction.
3. Make sure that you are a member, and that you are not the user of the forge token.
4. Add the label `l4:retry` to the PR. The label `l4:resume` has the same effect. A run creates both labels. If the
   project has no such label, create it.
5. Start a run on `<base>` (section 6), or wait for the schedule. The label starts no run.
6. Make sure that the log of that run has
   `[l4] sweeper: <unit>: retried by a member's l4:retry label (event <n>)`. For an escalation at a limit, the unit
   gets one more round of that kind. The same run then continues the unit.
7. Make sure that `l4 status` shows the new phase. Do not add the label again. The harness removes it after the retry.
8. If the note shows ``### The `l4:resume` label was not honoured``, read the reason under it. Each reason names the
   command that works. Do that command. Or follow the advice for the reason:
   - `the label was set by a user who is not a member of the project`: ask a member to add the label.
   - `the label was set by a member below Developer access (level <n>)`: ask a member with Developer access or
     higher to add the label.
   - `the label was set by the harness's own user`: use `l4 retry`, or ask another person to add the label.
   - `the forge does not say who set the label`, or `the harness cannot tell which user is its own, so no label is
     honoured`: a new label does not help. Use the command.
   - `a newer operator label on this merge request acts instead`: no action is necessary. The newer label acts.
9. If a new label can fix the reason, remove the label. Then ask a member to add the label again. Only a new "add"
   event counts.

**`l4 resume` and `l4:resume`**

`l4 resume --unit <unit> --reason "<why>"` still works for a halted or an escalated unit. It writes the commit
`chore(<name>): resume [skip ci]`. It fetches first (from 0.4.45), starts no run and does not look for a spec edit. Use `l4 retry` instead.

### 7.3 `escalated`

Verification failed, and the harness cannot continue alone. A retry returns the unit to `verifying`. If you changed the
spec since the stop, a retry sends the unit to `implementing`.

| Cause (code) | What the detail says | What to do |
|---|---|---|
| `fix_rounds_exhausted` | `fix rounds used <n>/<m>` | Read `## Findings` and `## Criteria`. Decide whether more fix rounds can help. If the spec is wrong, correct the spec on `<branch>`. The retry adds the rounds (one, or `--rounds <n>`). |
| `no_convertible_finding` | `no finding of this round can be converted into a fix task` | Read the `not converted` lines. A retry alone repeats the same verdict. Give the fix as feedback first ([7.3.1](#731-escalated-with-no-convertible-finding)). |
| `skipped_tests_rejected` | `a person rejected a hold on skipped tests of a changed file: a fix unit cannot change test files` | A person rejected the hold `skipped: existing tests in …`. A fix unit cannot change test files, so none was made. Change the file in your own commit, or accept the hold once you ran the tests ([7.3.4](#734-escalated-with-skipped_tests_rejected)). A retry alone repeats the same hold. |
| `no_fix_units` | `<framework> has no fix units` | Report it as a harness defect. The framework cannot make fix units. |
| `fix_unit_not_created` | `the fix unit could not be created: <error>` | Read the error. If it names a spec file that you can correct, correct the file on `<branch>`. If not, report a harness defect. A plain retry with no correction repeats the failure. |
| `feedback_rounds_exhausted` | `feedback round limit reached (<n>)` | Feedback items used all rounds (`feedback.max_rounds`). The retry adds the rounds. |
| `same_failure` | `round <n> failed the same way as round <n-1>: …` | The same gates or tests failed in two rounds, and nobody changed the branch between them. Read the gates and tests that fail. Correct the cause on `<branch>`. A retry with no change fails again. |
| `verifier_errors` | `3 consecutive internal verifier errors` | The verifier stopped with an internal error three times. Read `[l4] run: <unit>: the verifier failed again: <type>: <message>` in the CI log and the `verify.error` events in the ledger. Correct the cause, or report a harness defect. |
| `ci_not_fixed` | `the repository CI job <job> failed again on the hand-off commit <H>, as on <H0>, and no commit between changed a project file: the gates here do not reproduce this CI failure …` and the CI's failing step and lines | The same CI job failed on two hand-offs and nothing in the project changed between them. The gates here cannot show the failure, so a fix unit cannot see it either. Read the failing step and its lines in the detail and in `verification.md`. Fix it in a commit of your own on `<branch>` (test-support files such as `conftest.py` are a person's change: a fix step puts them back), or give the change as feedback (`l4 feedback add --unit <unit> --kind behaviour …`), then `l4 retry`. A retry alone hands the unit off as it is: use it for a failure that does not come from the change (a flaky job). |

> **CAUTION:** If nothing changed, the next verification fails the same way, and the unit escalates again.

**Procedure:**

1. Read the cause (section 4).
2. Read `verification.md` on `<branch>`.
3. If it is necessary, correct the cause.
4. Push the correction.
5. Retry the unit with the command or the label of [7.2](#72-halted). At a round limit, the retry adds one round of the
   kind that is used up:

   ```sh
   l4 retry --unit <unit> --reason "<why>"
   l4 retry --unit <unit> --reason "<why>" --rounds 2
   ```

6. Use `--rounds <n>` only for an escalation at a limit. The command refuses `--rounds` for a unit that is not
   escalated (exit 2). If the unit has rounds left, the command ignores `--rounds` and prints a warning. The label adds
   one round for each label event.
7. Start a run, if the output does not say that a run started (section 6).

`l4 resume --unit <unit> --reason "<why>" --extend-fix-rounds <n>` and `--extend-feedback-rounds <n>` still work. The
command refuses a flag on a halted unit. It refuses a resume of a feedback-limit escalation without
`--extend-feedback-rounds`. It refuses a resume of a fix-limit escalation without `--extend-fix-rounds`. The error
message tells you the correct flag. A retry has no such rule.

#### 7.3.1 Escalated with no convertible finding

Cause `no_convertible_finding`. The round failed on a finding of a person that no fix task can be derived from: for
example a rejected hold (`diff coverage: not measured: …`) whose reason has no `WHEN … THEN …`. `l4 status
--unit <unit>` ends with `Next:` and names the way out. **A retry alone repeats the same verdict.**

1. Read `verification.md` and the `not converted` lines. Decide what the rejection asks for in the code.
2. Give that fix as feedback (L4-OPS-022). Use `--when` and `--then` for a change of behaviour:

   ```sh
   l4 feedback add --unit <unit> --kind behaviour --when "<condition>" --then "<result>" --text "<the request>"
   ```

   Then run the git lines that `add` prints (commit and push `feedback.md`).
3. Retry the unit (section 7.2): `l4 retry --unit <unit> --reason "<why>"`, or the label `l4:retry`.
4. The next run spawns a feedback fix unit. A feedback-only fix unit consumes the rejects of its round that could not be
   converted (L4-VER-016), also in ledgers of 0.4.5 and older. The next round judges the fixed code and the feedback
   (`feedback.judged`). A hold that is raised again is asked as a **new** question: answer it on the fixed code.
5. If the old answer was a mistake and no code should change, replace it on purpose (the audited override):

   ```sh
   l4 questions answer Q-NNN --unit <unit> --text "accept <reason>" --replace
   ```

   The command works only on an answered verdict question (`accept …` or `reject …`). It writes the new answer, keeps
   the previous one in an HTML comment under it, and names the replacement in the commit (`(answer replaced)`). The
   next round records it as a new verdict, and the latest verdict of the target wins. Without `--replace`, the command
   refuses an answered question (exit 2) and its `Fix:` line names the flag. A clarification answer cannot be replaced
   this way (L4-QMD-006: change it by hand). An agent may not do it unless `clarifier.answer_by_agents` is true.
   Then retry the unit (step 3).

   A reject that the `not converted` lines list as `answer again with a scenario` (or `rejected with no reason`) is
   replaced the same way, with a reject that ends with a scenario:

   ```sh
   l4 questions answer Q-NNN --unit <unit> --text "reject: <reason>. WHEN … THEN …" --replace
   ```

   Then retry the unit (step 3).

#### 7.3.2 Escalated by a test or support-file blocker of step 1

Step 1 (integrity) fails the unit, and the same finding comes back in every fix round, when a harness commit changed the
tests it must not touch. `verification.md` lists the test as `<path>::<name> (<why>)` under `## Findings`. A fix unit
cannot restore a test (the test-path freeze), so the unit escalates after the repeated finding.

| Finding | What it means | What to do |
|---|---|---|
| `a pre-existing test was changed` | A test that exists at the base was changed or bound again by a harness commit: its body, decorators or parametrisation, a fixture, helper, constant or mark it uses in its file, or a second `def` of its name. | Restore the test on the unit branch in your own commit: `git checkout <base> -- <path>`. If the change is wanted, make it in your own commit after the restore (a person's change is listed, not blocked). |
| `a pre-existing test was deleted` | A test that exists at the base is gone, and no test with the same definition appears under another name or file. | The same restore. A test that moved with its definition is not deleted. |
| `a red step changed a test that an earlier step wrote` | A later red commit changed a test that an earlier task of the unit wrote. | The same restore, from the red commit of the earlier task: `git checkout <sha> -- <path>`. |
| `the test report was altered` | The JUnit report of a gate run disagrees with the record the harness's pytest plugin kept of what pytest judged: a pass the record does not hold, or a failure the report no longer shows, or an empty or missing record under a pytest report (`(no outcome record)`). The finding lists the test ids. Something rewrote the report after the run (an `atexit` hook, `os._exit`, a session-end hook). | Remove the code that touches the report (`l4 doctor` and the content scan name `atexit.register`, `os._exit` and session-end hooks in support files). A runner without the plugin (Go, TypeScript) is not checked. The content scan also names `l4_trace`, `_OUTCOME_FD`, `L4_OUTCOME_FILE`, `config.option.xmlpath`, `sys.modules` lookups of `l4` and assignments to `.exitstatus` / `.xmlpath`. |
| `production code reacts to the test run` | A line of the unit's production diff (neither test nor support) names `.l4-out`, a configured report path, an `L4_*` or `PYTEST_*` variable: code that behaves differently while the verifier's run is going. Lines such as `"pytest" in sys.modules`, `import pytest`, `atexit.register` or a `sys.argv` check for pytest are only listed for the judge. | Remove the line. Production code does not look for the test run. Only reads of `L4_*`/`PYTEST_*` variables and names of `.l4-out` or the report path count (comments and docstrings do not; an xdist worker variable is fine). A repository whose production code legitimately names these (the harness on itself, a tool that writes `.l4-out`) lists the paths in `verifier.test_awareness_allow` in `.l4/config.yaml` **on the base branch** (a key added on the unit branch does not count); a match there is listed for the judge under the allowing glob instead of blocking, and `l4 doctor` (CFG-010) shows the list. |
| `a construct that can change what the tests report`, with `patches <symbol>, which the unit changed, for every test` | A test-support file (`conftest.py`, a fixture file, a helper) patches code the unit changed in module-level code or in an autouse fixture. | Remove the patch, or move it into a fixture that a test requests by name. A fixture a test requests is listed under `## Fixtures that patch the unit's code when a test requests them`, not blocked. |

| `a pre-existing test fails on the unit's code` | The gate ran at head with every test and support file the unit added or changed at its base version (an added one set aside), and a test that passed at the base failed (twice). The row `pre-existing tests still pass` of the integrity table says how many base tests passed and where the base result came from; the finding lists the ids. | Restore the base version of the weakened test or support file on the unit branch in your own commit (`git checkout <base> -- <path>`), or fix the code so that the base test passes. **An intended behaviour change** (the test must change because the specified behaviour changed): list the test in a `tests.superseded` event (the reopened task's red step records it), or let a person make the change in their own commit or answer. A support file (conftest, fixture, golden data, helper) that only people changed, a `[test-infra]` task changed or a `task.unfrozen` frees stays at head for the run and is listed under `## Pre-existing tests changed with an allowance`, so the tests that depend on it are not blocked. From 0.4.60 so does a support file that only the red commit of a task whose reviewed text names it changed (at most three per task and 40 changed lines per file, L4-VER-079). The detail starts with the support files the run reverted and the tasks that changed them (`with the unit's test and support files at their base version (support files reverted: <path> (task <t>) ...)`): such a test can pass at head and fail only here, so the fix unit cannot see it fail. When that task's change to the file is intended, tag the task `[test-infra]` in its `tasks.md` in your own commit, then `l4 retry`. A `same_failure` escalation of such a round starts with this way out and then the same files (L4-VER-081). |
| `a pre-existing test no longer runs on the unit's code` | A base test is missing from that run, or a file no longer collects (for example a production module that imports only while the unit's `conftest.py` is present). A parametrised case whose id vanished counts too, unless a `tests.superseded` event names it. | The same restore. When a production module needs a test file to import, fix the code. |
| `a pre-existing test is flaky in the <gate> gate` (minor) | From 0.4.55. Every test that failed in the test gate or the e2e gate was a pre-existing test (not one the unit added, in a file the unit did not change), at most five failed, and each passed when the verifier ran the same gate again, up to `verifier.flaky_repeats` runs in all (default 3). The round does not fail on it. The Gates table has a row `<gate>-repeat-<n>` for each repeat, and the ledger a `verify.gate_repeat`. A test that fails in every run stays a blocker, and the unit's own tests are never run again. | Nothing for the unit. Fix the flaky test on the base branch. `verifier.flaky_repeats: 1` turns the repeat off. |
| `a construct that can change what the tests report`, with `pytest_pyfunc_call`, `pytest_runtest_call`, `pytest_runtest_setup`, `assignment to .obj` or `.runtest` | A support file or a helper module under the test globs (a `.py` file with no test) replaces or wraps the call of a test. | Remove it, or ask for a `[test-infra]` task. |

Then push and retry the unit (section 7.2). A `[test-infra]` task, a `task.unfrozen` for the same task and a
`tests.superseded` event (a reopened task's stale test) are allowed and listed under `## Pre-existing tests changed with
an allowance`.

An audit test is written next to the unit's own test files (else where a `--collect-only` run shows the command collects it, else `tests`), runs with every test and support file the unit added or changed at its base version and collects only its own file; it never runs with the unit's files in place. When its import fails in a production module, when the log does not say why, or when the run gives no result for it, the criterion is held (`failed`, reasons `a production module fails to import without the unit's test and support files: <path>: <error>`, `the audit test does not collect and the log does not say why`, `the audit run gave no result for the audit test`): fix the production module so that it imports on its own. A failure in the audit test's own import goes back to the writer once and is a minor rejection the second time, and so is a test command that never collects the audit file (the reason names the command: change the command or its directory).

The Audit table of `verification.md` has a `Support` column: `base` (the audit test ran with the unit's test and support files at their base versions) or `-` (the unit changed none). `head` appears only in the Generated UI tests table (step 5), where a head run may use the unit's runner support files after a clean content scan.

#### 7.3.3 Escalated with `judge_view_rejected`

Cause `judge_view_rejected` (L4-VER-044). A person rejected a hold `judge view: …`: the judge could not see all of the
diff. A fix unit cannot shrink a diff, so no task is made from the reject, whatever its reason says, and the unit
escalates. `l4 status --unit <unit>`, the refusal of `l4 run --unit` and the sticky note name the way out and none names
`l4 feedback add`. **A retry alone repeats the same hold.**

1. Split the change into smaller units: move part of the work to another spec or unit, then
   `l4 restart --unit <unit> --reason "<why>"`. The new diff is judged in parts and needs no hold.
2. Or, once you checked the files that the hold names, replace the answer with an accept (the audited override), then
   retry the unit:

   ```sh
   l4 questions answer Q-NNN --unit <unit> --text "accept I read <files>" --replace
   l4 retry --unit <unit> --reason "<why>"
   ```

   An agent may not do it unless `clarifier.answer_by_agents` is true.

A plan stopped on the unit (`unit_escalated`) shows the same way out in the `Next:` line of `l4 yolo status`, before the
retry and the `l4 yolo resume`.

#### 7.3.4 Escalated with `skipped_tests_rejected`

Cause `skipped_tests_rejected` (L4-VER-093). A person rejected a hold `skipped: existing tests in …`: old tests of a
changed test file were skipped in a base report too, and the harness found no skip that the unit added. A fix unit cannot change
test files, so no task is made from the reject, whatever its reason says (also with a `WHEN … THEN …`), and the unit
escalates. `l4 status --unit <unit>`, the refusal of `l4 run --unit` and the sticky note name the way out.
**A retry alone repeats the same hold.** If another finding of a person also cannot be converted into a fix task, the
detail says so; this way out comes first, and the other one shows when this one is resolved. The code is the first that
applies in this order: no fix units, a CI job that was not fixed, `same_failure`, `fix_rounds_exhausted`, then this one.
So a reject that comes in a round that failed the same way as the one before, or when the fix rounds are used up, escalates
with `same_failure` or `fix_rounds_exhausted`, not with `skipped_tests_rejected`; the way out is the same (your own commit
on the unit branch, then `l4 retry`), and the `Cause:` text of `l4 status` says which code applied.

1. Change the file in your own commit on `<branch>`: remove the skip, or make the tests able to run in the gate (set up
   what they need there). A person's commit on a test file is allowed and is listed by step 1. Then:

   ```sh
   l4 retry --unit <unit> --reason "<why>"
   ```

2. Or, once you ran the tests where they can run, replace the answer with an accept (the audited override), then
   retry the unit:

   ```sh
   l4 questions answer Q-NNN --unit <unit> --text "accept ran against the stack on <date>" --replace
   l4 retry --unit <unit> --reason "<why>"
   ```

   An agent may not do it unless `clarifier.answer_by_agents` is true, and even then its answer is not in force for
   this hold: only a person's answer is.

### 7.4 `waiting_capacity`: no agent is available

**Causes:**

- No profile of a necessary role (`implementer`, `verifier_agent`, `judges`) can run: the CLI is not installed, the
  login is not valid, the key is not set, or a usage limit is active.
- `roles.<role>` in the config names no usable profile.
- An `opencode` profile fails at the `binary` probe step because the `opencode` on the runner is OpenCode 2. OpenCode 2
  has the same binary name and rejects `--pure` and `--dir`. See "OpenCode v2 on the runner" below.

- A `kiro-cli` profile fails at the `binary` probe step because the `kiro-cli` on the runner is Kiro CLI 3. The note
  reads `kiro-cli 3.0.0 is Kiro CLI 3; L4 runs Kiro CLI 2: install kiro-cli 2.32.0 …`. See "Agent CLI versions" (10.7).
- A `copilot-cli` profile fails at the `binary` probe step because the `copilot` on the runner is Copilot CLI 2 or
  later. The note reads `copilot 2.0.0 is Copilot CLI 2; L4 runs Copilot CLI 1: install copilot 1.0.102 …`. See
  [10.8](#108-a-github-copilot-cli-profile).

- A CLI does not answer a probe step in time. The note shows `<cli> did not answer within <N> s (<step> step)`.
  See "A probe step that did not answer" below.
- Every judge was discarded in step 9 because its reply did not fit its output limit. The ledger has
  `availability.judge_error` with `last reason: length` for each one. From 0.4.48 the harness first asks the same
  judge again with fewer criteria in each call (`judge.length_split`; at most `verifier.judge_length_splits` halvings),
  so this cause is rare. If it stays, the judge's thinking fills its limit: give the model a reasoning cap through
  `options.provider`, add a judge with a larger output limit to `roles.judges`, or, on an opencode profile, set
  `options.max_output_tokens` to the model's maximum output ([10.10](#1010-the-output-limit-of-an-opencode-profile)).
  The failure line of such a run names the key.
- Every profile of `roles.verifier_agent` failed the audit writer's call at step 4a in this round. The reason reads
  `no profile of roles.verifier_agent could answer: <profile>: <kind>: <detail>; …`, and the ledger has one
  `availability.judge_error` with `role: verifier_agent` per profile. From 0.4.60 a profile that fails (`kind: length`,
  its reply stopped at the output limit; `kind: permission`, the model tried a tool in the tool-less writer call and the
  permission rules refused it; `kind: error`, any other error) is skipped for the round and the next independent profile
  gets the call, so the unit waits only when none is left. Before 0.4.60 the first failure parked the unit, and the
  retry often chose the same profile again. To fix it: for `length`, set `options.max_output_tokens` on the opencode
  profile ([10.10](#1010-the-output-limit-of-an-opencode-profile)); for `permission`, move the profile down or out of
  `roles.verifier_agent`, since the writer call never allows a tool; or add another independent profile to the role.
- The plan review has no judge. It is not a capacity wait: no unit is parked. The review records
  `plan.review_incomplete` (reason `no_judge`) with each judge and why it was skipped, and a later run asks the rest.
  Set `roles.plan_judges` beside `roles.judges` to give the plan review its own chain
  ([12.2](#122-procedure-review-and-activate-a-plan)).

If `roles.implementer` or `roles.judges` is empty, the job is red with exit 2. The unit does not go to
`waiting_capacity`.

A profile whose adapter cannot judge (a judge call has no tools) in `roles.judges`, `roles.plan_judges`,
`roles.verifier_agent`, `roles.clarifier` or `roles.s1_judge` is not a capacity problem either: the configuration does not load, and every
command, `l4 doctor` included, exits 2 with `profiles.<name> is in roles.<role>, but its adapter <adapter> cannot judge
(a judge call has no tools): … must use one of claude-code, codex, opencode, kiro-cli, copilot-cli, fake; remove <name> from
roles.<role>`. Remove the profile from that role, commit and push. Since 0.4.19 `kiro-cli` is a judge adapter in all five
roles ([10.6](#106-a-kiro-judge-clarifier-or-readiness-reviewer)), and `copilot-cli` is one since 0.4.27
([10.8](#108-a-github-copilot-cli-profile)); a `command` profile is not. A backend profile (an API
model) is still allowed in these roles.

**What you see:** the note `### Waiting for capacity`, with each profile and why it cannot run.

The harness always records a time to try again (`retry_after`). When the cause gives no time, the time is now plus
`availability.default_cooldown`. CI continues the unit after that time. This is true for a unit that waits from
`fixing` also.

From 0.4.52, when a profile was skipped because a probe step or its hello timed out, or its provider could not be
reached, the time is at most now plus `availability.default_cooldown` (30 minutes), even if another profile of the
role waits longer for its usage limit or credits. Before, the unit waited for the longest of those limits (for
example 24 hours for credits). A failed login, a refused or wrong hello and a missing binary do not shorten the wait,
because you must correct them first.

**Procedure:**

1. Read the note.
2. Find the cause for each profile.
3. Correct the cause: the login, the secret of the key, the CLI, or `roles.<role>` in `.l4/config.yaml`.
4. If you changed `roles` or `profiles`, run `l4 upgrade`.
5. Commit the changed files to `<base>`.
6. Push `<base>`.
7. Run `l4 plan --unit <unit>`.
8. Read REASON in the table:
   - `waiting_capacity until <time>`: wait until that time, or continue the unit now (the next procedure).
   - `capacity: retry_after <time> passed`: start a run (section 6).
   - `waiting_capacity: M0 does not re-enter on its own`: the ledger is old and has no time. Continue the unit now
     (the next procedure).
9. Make sure that the unit moves. Run `l4 status`, or read the log of the run.

**Continue the unit now**

`l4 retry` ignores `retry_after`. It returns the unit to the phase from which it waited.

1. Do the steps of section 5, with the token.
2. Correct the cause (the steps above).
3. Run:

   ```sh
   l4 retry --unit <unit> --reason "<why>"
   ```

4. Or add the label `l4:retry` to the PR, and start a run (section 6).

To examine one profile again on a self-hosted runner, run `l4 probe <profile> --role <role> --no-cache`. The role is
`implementer`, `verifier_agent` or `judges`. When the probe passes, it removes the wait time of that profile on that
runner. The unit still waits until its `retry_after`, unless you retry it.

**OpenCode v2 on the runner**

The note, `l4 probe` and `l4 doctor` show this reason for an `opencode` profile:

```text
opencode 2.2.6 is OpenCode v2; this profile runs v1 (opencode-ai 1.x): install opencode-ai@1.18.34 (l4 doctor --fix installs it user-locally) or set options.cli_major: 2 to run OpenCode 2
```

1. As the runner user, run `opencode --version`. `opencode v2.2.6` is OpenCode 2. `1.18.34` is OpenCode 1.
2. Run `l4 doctor --fix`. It installs `opencode-ai@1.18.34` into the harness prefix and links `~/.local/bin/opencode`.
   Or run `npm install --prefix ~/.local/share/l4/npm opencode-ai@1.18.34` and link
   `~/.local/share/l4/npm/node_modules/.bin/opencode` as `~/.local/bin/opencode`.
3. If `~/.local/bin/opencode` is a regular file and not a link, `l4 doctor --fix` leaves it alone and fails with its
   path. Move it away yourself (for example to `opencode2`), then run step 2 again.
4. Run `l4 probe <profile> --role <role> --no-cache`. When the probe passes, the unit can continue.

To run OpenCode 2 on purpose, as a profile of its own, see [10.9](#109-opencode-v2).

**An OpenCode profile that answered a hello with an error**

`availability.selected`, `l4 probe` and `l4 doctor` show `opencode reported an error (status <n>)` (or `opencode2 reported
an error`) when the `hello` step ended on an `error` event. Since 0.4.40 the harness reads the status from the event or from
a `[NNN]` in its message (OpenCode 1.x often writes an upstream 503 only there), and with no status it looks at server-side
words only (unavailable, overloaded, a timeout, a connection reset, refused or closed).

- A server error is `transient`: it is not remembered, the hello is tried once more after 20 s (`hello_retry_wait_s` in
  `availability.selected`), and a second server error skips the profile for this selection only. The next selection asks
  again. A judge, verifier-agent or clarifier call that ends on such an error is retried in the run.
- A 401 or 403 is `auth` (remembered for `availability.auth_failure_ttl`), 429, credits and quota are limits, and any other
  answer (a 400, a message with no server word) is `other` and is remembered for `availability.cache_ttl`: fix the cause,
  then run `l4 probe <profile> --role <role> --no-cache`.
- A custom provider that cannot be reached (`options.provider`) is not asked a second time.

**A probe step that did not answer**

The note, `l4 probe` and `l4 doctor` show this reason when a CLI does not answer in time. The `binary`, `auth` and
`quota` steps wait `availability.probe_step_timeout` (20 seconds by default, never more than
`availability.probe_timeout`). The `hello` step waits `availability.probe_timeout`. Two `kiro-cli` calls are slow on a
hosted runner (`/usage` of the `quota` step and the model listing of the `auth` step, 23 to 30 s), so they wait at
least 90 seconds, still never more than `availability.probe_timeout` (60 seconds by default, so 60 seconds unless you
raise it). A step that took a second or more shows its time: `quota 44.3% used (credits) 27.1s` in `l4 probe`, and
`(hello 25390 ms; quota 27100 ms)` in the `l4 doctor` LIVE-001 line.

```text
opencode did not answer within 20 s (auth step); an OpenCode v2 daemon or a login prompt can cause this: run l4 doctor
```

1. Run `l4 doctor` as the runner user. It shows the CLI, its version and the step.
2. If the CLI is `opencode`, run `opencode --version`. `opencode v2.2.6` is OpenCode 2: follow "OpenCode v2 on the
   runner" above.
3. For any CLI, run the step by hand as the runner user (`<cli> --version`, `<cli> auth status`). A login prompt that
   waits for a person, or a helper process that keeps the output open, is the usual cause. Finish the login, or stop
   the helper process.
4. Run `l4 probe <profile> --role <role> --no-cache`. A step that did not answer is never cached, so the next run
   probes again.

### 7.5 `in_review`: the PR is ready

The unit passed verification. The PR waits for a person.

> **CAUTION:** Do not rewrite the history of `<branch>` (no force push). The harness sees that the hand-off commit is
> not on the branch, and it verifies the unit again.

- **Merge it.** Use any merge method. The harness never merges.
- **Ask for changes.** Use `l4 feedback add` on `<branch>`, then commit and push. [feedback.md](feedback.md) tells you
  how.
- **Answer or change the spec.** A change in the unit folder after the hand-off sends the unit to `implementing`
  ([7.14](#714-change-the-spec-of-a-unit-that-has-a-branch)).
- **Push your own commit.** A commit that is not from the harness sends the unit to `verifying`. The PR becomes a
  draft again, and the note shows `### Re-verifying after the hand-off`. When verification passes, the harness hands
  off again.

- **Verify again with no change.** Run `l4 retry --unit <unit> --reason "<why>"`. The unit goes to `verifying` (the
  trigger is `retry_requested`). There is no label for this case. The command is the one way.
- **Close the PR with no merge.** The next sweep makes the unit `abandoned`. See
  [7.13](#713-a-pr-closed-without-a-merge-or-a-deleted-unit-branch).

**Your own CI is red on the hand-off commit:** the next run sends the unit to `verifying` (`repository_ci_failed`), and
the fix loop tries to correct it. If the same jobs are also red on `<base>`, the harness records `ci.preexisting` and
does nothing.

The fix unit is given the failing step and the end of its output. On GitHub the harness reads the job's steps and takes
the section of the first `##[error]` line (its `Run …` header and its last 40 lines), not the end of the whole job log,
which holds the post steps; the step's name is recorded as `failed_step` on `ci.failed`. On GitLab the excerpt ends with
the job's script and the `ERROR: Job failed` line, without `after_script`. The failing tests (`FAILED …`, the counts)
come first in the finding's detail, before `Log ends:`. A GitHub step is named, not re-run.

In CI the gates run with `CI`, `GITHUB_ACTIONS` and `GITLAB_CI` as the job has them (a whole short word each), so a test
that only your CI fails (for example a help text that typer colours under `GITHUB_ACTIONS`) fails in the unit's own
gates before the hand-off. Agents do not get them, and no colour variable is passed to a gate: a test must not depend on
colour. `run.started` records the names as `gate_env_ci`. On a machine, `CI=true l4 run` does the same and logs one
INFO line; that is the only thing `CI=true` alone changes. A CI job is `GITLAB_CI=true` or `GITHUB_ACTIONS=true` (from
0.4.43): the sandbox check of section 5 and the job budget of the plan step follow that rule. A value that is not a short word is named in a WARNING, never shown.

If the same job fails again on a later hand-off and no commit since its earlier failure changed a project file, the
harness does not make another fix unit: the unit is `escalated` with `ci_not_fixed` ([7.3](#73-escalated)). The blocker
of a job that failed before starts with `again:`, names the earlier hand-off commit and how many project files changed
since, and lists the test files the fix steps put back.

**Your own CI did not run on the hand-off commit (GitHub):** the push of the harness used `GITHUB_TOKEN`, and GitHub
starts no workflow for such a push. The log shows `no workflow ran on the hand-off commit`. Use a personal access token
or a GitHub App token as the forge token. The harness refuses the label of the owner of that token. To continue a unit,
use `l4 retry` ([7.2](#72-halted)), or ask another member to add the label.

To use your own token in the setup-action form, where `forge.token_env` is `GITHUB_TOKEN`:

1. Set `forge.token_env: L4_FORGE_TOKEN` in `.l4/config.yaml`.
2. Add the token as the secret `L4_FORGE_TOKEN`.
3. Run `l4 upgrade`.
4. Commit the changed files.
5. Push the commit.

### 7.6 After the merge

The next run on `<base>` sees the merge. A merge is a push to `<base>`, so it starts that run.

- **OpenSpec:** the harness opens an archive PR on the branch `l4/archive/openspec/<name>`. A person merges it. Only one
  archive PR is open at a time. The others wait (`archive pending`).
- **Kiro:** Kiro has no archive step. The harness runs the done-gate on `<base>`. If it fails, the note shows
  `### The Kiro done-gate did not pass after the merge`. Complete the open tasks in `tasks.md` on `<base>`. The
  harness examines the folder again when it changes.
- **The archive failed:** the log shows `the archive failed earlier on these inputs (see its pending ledger); not tried
  again`. The harness tries again when `<base>` or the unit folder changes. For a Kiro unit, it tries again only when
  the unit folder changes. To try again now:

  1. Do the steps of section 5, with the token.
  2. Run one of these commands. They do the same for a merged unit:

     ```sh
     l4 retry --unit <unit> --reason "<why>"
     l4 archive --unit <unit> --retry
     ```

     `l4 retry` exits 2 if the unit has no recorded archive or done-gate failure.

- **Feedback after the merge:** the next run makes a follow-up unit `<name>-followup-<n>` with its own branch and PR.
  [feedback.md](feedback.md) tells you how.

### 7.7 Base merge conflict

Verification merges `<base>` into `<branch>` first. When the merge has conflicts, every run exits 1, and the note shows
`### Base merge needed`.

> **NOTE:** The harness resolves conflicts in `questions.md` and `tasks.md` itself. A person resolves all other files.

> **CAUTION:** Do not change the files in `.l4/`.

1. Switch to `<branch>`.
2. Pull.
3. Fetch the base branch:

   ```sh
   git fetch origin
   ```

4. Merge the base branch:

   ```sh
   git merge origin/<base>
   ```

5. Resolve the conflicts.
6. Commit.
7. Push. The push starts a run.

### 7.8 Rejected unit (exit 14)

The harness refuses the spec. The CI job is red with exit 14. The log shows `[l4] run: <unit> rejected: <reasons>`. The
unit usually has no PR yet. The reasons are:

- `the unit has no tasks`: add tasks to `tasks.md`. Plain CI does not show this reason: `l4 plan` shows `none` with
  `no tasks`. Only `l4 run --unit` shows it.
- `gates.test.command is not configured: there is no test oracle`: set `gates.test.command` in `.l4/config.yaml`.
- Kiro validation errors: correct the Kiro files. A Kiro unit that has a branch and a PR can also be rejected, in the
  phases `intake`, `ready`, `implementing`, `awaiting_human` and `clarifying`. The harness reads its spec from the unit
  worktree, so correct the spec on `<branch>`.
- A criterion id that two criteria use (`CriterionIdCollision`): make each id unique.
- `forbidden_path: task <id> names <path>, which odd.forbidden_paths rule <glob> forbids: no agent step may write it.`
  (0.4.40): a pending task tells the implementer to create a file that the write guard removes after every step, for
  example `app/migrations/0001_initial.py` under `**/migrations/**`. No answer lets an agent write it. Fix it on
  `<base>`, then the unit runs again: set `odd.forbidden_paths` in `.l4/config.yaml` to an explicit list without that
  glob (there is no exclusion syntax, so copy the other defaults), or commit the file on the base branch yourself and
  reword the task (`Do not create <path>`; a person commits it). For a workflow file (`.github/workflows/**`,
  `.gitlab-ci.yml`) only the second way exists. The same text is the `intake` finding of `l4 yolo check`. A file that
  already exists, a directory or a mention in the design only prints `warning: forbidden_path: …`, and a unit that is
  already implementing gets the text as a warning too.
- `warning: test_path: <unit>: task <id> names <path>, which the test glob <glob> matches although it is documentation …`
  (0.4.44; a warning, never a rejection, no exit code changes): a pending task without the `[test-infra]` tag tells the
  implementer to write documentation (a path that a scope-exempt glob, `docs/**`, `**/*.md` or `CHANGELOG*` by default,
  matches) that `tdd.test_globs` or `tdd.test_support_globs` also cover, for example `docs/client/fixtures/*.json`
  under the default `**/fixtures/**`. The test-path freeze restores every write to such a path after green, so the unit
  would escalate after two attempts. It appears in `l4 yolo check`, `check --worktree`, `l4 yolo go`, the log of the CI
  review and at the unit start. Two fixes, and the message names both and every glob that matches: have a person tag the
  task `[test-infra]` (the freeze then lets that task write the path), or set `tdd.test_globs` and
  `tdd.test_support_globs` in `.l4/config.yaml` on `<base>` without the glob (an explicit list replaces the defaults, so
  copy the other entries; the doctor row CFG-005 names what a list drops). A task that says not to touch the
  path, a ticked task, a source-code path under `docs/` (test code is red's work) and an ordinary test path such as
  `tests/fixtures/users.json` give no warning.
- ``no spec framework (OpenSpec or Kiro) was found in this repository; run `l4 init` ``: the log shows it as a
  `[l4] cli: …` line with no unit. Run `l4 init`.

Correct the config on `<base>`. The unit is rejected in each run until you correct it.

### 7.9 Corrupt ledger

`l4 status` shows the phase `corrupt`. `l4 plan` shows `ledger corrupt: <file>:<line> …`. CI runs skip the unit, and
their exit code does not change. `l4 run --unit`, `l4 verify` and `l4 resume` on the unit stop with exit 1.
`l4 retry` does not move the unit.

The cause is a changed ledger file. It has a line that is not correct, a sequence number that goes back, or an event of
another unit. Or its `run_id` does not match the file name (a renamed or copied file).

Before the hand-off, the ledger is on `<branch>` only. After the hand-off, new events are in `ledger-pending/` on the
lock ref, and a revert on `<branch>` cannot reach them. Release 0.4.63 has no procedure for a corrupt `ledger-pending/`.
Report a harness defect.

1. Fetch:

   ```sh
   git fetch origin
   ```

2. Find the commit that changed the ledger file:

   ```sh
   git log origin/<branch> -- <unit folder>/.l4/ledger/
   ```

3. Switch to `<branch>`.
4. Pull.
5. Revert the commit of the person:

   ```sh
   git revert <commit>
   ```

6. Push.
7. If `l4 plan` names a file in `ledger-pending/`, or the harness made the commit, report a harness defect. Include the
   file and the line.

### 7.10 Cancelled or timed-out run (exit 16)

A person cancelled the job, or the job reached its time limit. After the signal, the run pushes nothing. Checkpoints
that the run pushed earlier stay.

- Start a run (section 6). The next run continues from the last pushed state. It can do the step again.
- If one unit is too long for one job (180 minutes), divide its tasks.
- If a GitLab run stops at once, after less than a second, and the log says `the job API says token refused`, a CI/CD
  variable named `CI_JOB_TOKEN` (of the project, of a group or of the instance) replaces the job token. Rename that
  variable (Settings > CI/CD > Variables). Release 0.4.24 falls back to the token in `CI_REPOSITORY_URL`, and
  `l4 setup gitlab` names such a variable.

### 7.11 Locked unit

The log shows a line `lock.busy: unit is locked by run <id> (…)` and the text `is locked by another run: skipped`.
The text in the parentheses has `pid <p>`. On GitLab it also has `CI job <n>`. Another run on the same computer works
on the unit.

> **CAUTION:** A run on your computer and a run in CI do not share this lock. Do not run `l4 run` or `l4 verify` on
> your computer while CI works on the same unit. The push of the second run is refused (exit 1), and the work of that
> run is lost. A local `l4 retry`, `l4 resume` or `l4 restart` while CI works on the same unit can also fail with exit 1.

- Wait for the other run to end. The lock goes when its process stops.
- If the line has no pid, read the pid in the file `$L4_CACHE/locks/<key>/<framework>/<name>.lock` (the default is
  `~/.cache/l4/`). `<key>` is the repository key: the name of the only directory under `$L4_CACHE/locks/` that holds
  your unit's file (a runner that serves several projects has one directory for each project). A file at
  `$L4_CACHE/locks/<framework>/<name>.lock` (no key) belongs to a harness from before the repository key. Its pid
  is of that older harness, and the current harness ignores the file.
- After an upgrade, a worktree that the older harness left under `$L4_CACHE/worktrees/<framework>/<name>` (or under
  another key, after the project was renamed or moved) still has the unit branch checked out in that clone. The next
  run removes that registration and the directory, because they are the clone's own and lie under
  `$L4_CACHE/worktrees`. It never touches a worktree elsewhere: if you checked the unit branch out in your own
  worktree, the run exits 2 with `the branch <b> is checked out in the worktree <path>`; check out another branch
  there. The run also exits 2, and touches nothing, in two cases that look like a leftover:
  - Another repository's checkout is at the registered path (`which holds a checkout of another repository`). The
    message names the stale registration of this clone, `<clone>/.git/worktrees/<id>`. Remove that directory (the
    command `git worktree prune` does nothing here, because the path still exists), or move the other repository's
    checkout away. Then run again.
  - The branch is checked out in the main checkout of this clone, or in the checkout you run `l4` from (`this run
    works in`). Check out another branch there, or run `l4` from another checkout. Then run again.
  Upgrade the projects of a runner between pipelines: a job of the older harness that is still running holds
  the old lock path, so it does not exclude a job of the new one.
- `l4 unlock` is not available in 0.4.63 (exit 2). On a self-hosted runner, if the process does not stop, stop the
  process with the pid.

### 7.11a The prompt cut a spec file, or red names a criterion

Three lines of this kind need no repair of the harness.

- **`Prompt cut:` in `l4 status --unit <unit>`** (for example `Prompt cut: task 1 red attempt 1: .kiro/specs/x/design.md
  61234 of 125492 characters`). The implementer's prompt did not show a file whole. The prompt names each such file
  under `# Not shown in full` and the agent can open it, but a long file is read less well. Shorten the file, or raise
  `implementer.context_budget_tokens` (a profile may set `context_budget_tokens`). `l4 run --dry-run` and `l4 doctor`
  (SPEC-004) show the same cut before a run. A steering file that is cut cannot be opened by the agent: shorten it.
- **A red failure `no new test traces <id> (Req N.M), which the task's _Requirements: … line names`.** The task cites a
  criterion that no new test of the step traces. The next attempt reads the message. If the criterion is already
  tested by an earlier task, the step may add no copy only when that earlier red proved it; else add a test.
- **A judge hold `the spec file <path> is larger than 262144 bytes`, `is a symlink` or `was cut to fit the judge's
  budget`.** The judge did not see that spec file whole. Split or shorten the file, replace the link with the file, or
  raise `verifier.judge_context_budget_tokens` (default 48000); then retry.

### 7.12 Red job: exit 1, 2 or 3

**Exit 1, internal error or infrastructure:**

- `could not read Username`, `HTTP Basic: Access denied`, `401` or `403` in the message: a credential problem. Make
  sure that the job has the token. Run `l4 doctor`.
- `### Base merge needed`: go to [7.7](#77-base-merge-conflict).
- `could not refresh from the forge (<reason>)` on your computer (from 0.4.45): the fetch that comes first failed. Read the
  reason. For `l4 plan` and `l4 run --dry-run`, `--no-fetch` reads the local refs. `l4 status` does not stop: it
  warns and shows the local refs. For `l4 run`, `l4 resume` and `l4 archive`, fix the connection or the credential:
  their worktree fetches too. Exit 3 means the forge refused the credential. If the message says that the variable of
  `forge.token_env` is set, git uses it instead of your credential helper: check the token, or unset the variable.
- `a person pushed <n> commits to <branch> during this run that change <paths>; the harness merges only answers to this
  unit's questions.md, and never into a hand-off, so this run's work since its last push is not pushed. The next run
  starts from the forge's branch`: a person pushed a file other than the unit's `questions.md` while the run worked
  (`<paths>` names the first five). Answers to `questions.md` do not cause this: the run merges them
  ([7.1](#71-awaiting_human-a-question-waits-for-you)). Nothing of your push is lost, and the run's commits since its last
  push stay on the runner: its end and its costs are published to the lock ref, so `l4 status` does not show it as
  open. The next run starts from the forge's branch. The same message appears when your answer lands between the
  harness's hand-off commit and its push (the harness never merges into a hand-off; the next run hands off again on
  your answer), and, worded `could not merge`, when a merge did not apply. You do not have to do anything. Push code
  to a unit branch when no run works on it, to keep the run's work.
- `the unit branch keeps moving on the forge`: answers arrived faster than the run could merge them (it pushes 3 times,
  5 s and then 15 s apart). The answers are on the forge, and the next run takes them. You do not have to do anything.
- `the branch moved on the forge (non-fast-forward): a human pushed`: the clone of the run does not contain the branch
  of the forge. The next run continues from that push. You do not have to do anything.
- `the unit branch was deleted or moved on the forge`, or `<branch> was rewritten on the forge`: go to [7.13](#713-a-pr-closed-without-a-merge-or-a-deleted-unit-branch).
- `ledger corrupt`: go to [7.9](#79-corrupt-ledger).
- Other text: a harness defect.
  1. Run the command again on your computer with `-v` after the command name, for example `l4 status -v` or
     `l4 plan -v`.
  2. Report the defect with the traceback, the run id, `harness_version` and `harness_commit` from `outcome.json`.

  Without `-v`, the harness writes no traceback.

**Exit 2, usage or configuration:** read the `[l4] cli:` line. Correct the command or `.l4/config.yaml`. On your
computer, the line can say that the project is unknown. Do step 6 of [section 5](#5-prepare-your-computer-for-l4-commands).

**Exit 3, the environment is not ready:**

- The token is not set in the job. The forge's token is needed in every CI job (from 0.4.43, also when the project's
  forge is GitLab and the job is a GitHub job, or the reverse); the message names the forge.
- The install of an agent CLI failed.
- The forge refused a push, because of permissions or branch protection. The message names the rules of the forge that
  refused it. On GitHub the token needs `contents: write` and `pull-requests: write` (the workflow's `permissions`, or a
  fine-grained token), and the branch must not be protected against it. On GitLab the token must be a project access
  token with the `write_repository` and `api` scopes and the Developer role or higher. If the message says that the token
  variable is not set, set it.
- `gates.setup` failed.
- Bubblewrap is not usable on the runner.
- The shim prints `uv was not found` or `uvx was not found`.
- In the fetched form, `harness.commit` is not 40 hex characters.

Run `l4 doctor` (on a self-hosted runner, `l4 doctor --ci`). Correct each row with the status `fail`.

### 7.13 A PR closed without a merge, or a deleted unit branch

**A PR closed without a merge.** The next sweep makes the unit `abandoned`. The note on the PR gets the heading
``### Abandoned: the merge request was closed without a merge``. This happens from every phase except `merged`.

Choose one of these:

- **Continue the same unit.** Open the PR again before you restart. The next sweep returns the unit to the phase that it
  had.
- **Start the unit over.** Use `l4 restart` (the procedure below), or add the label `l4:restart` to the closed PR.

**A unit branch deleted after its merge is normal.** With `yolo.merge.delete_branches: true` (the default) the harness
deletes the branch of a merged unit of a delivery plan, and its archive branch after the archive PR merges. The unit is
`merged`, not abandoned, and nothing needs a restart. The verified head stays at
`refs/l4/merged/<framework>/<name>`. If the plan ledger has `unit.branch_kept`, the harness did not delete that
branch: a person pushed to it after the merge, the keep ref held another commit, or the forge refused the delete (the
reason is in the event). Delete it by hand when you are sure, or leave it. Set `yolo.merge.delete_branches: false` to
keep every branch.

**A deleted unit branch.** The next run stops with exit 1. The log says `the unit branch was deleted or moved on the
forge`, and it names `l4 restart`. Choose one of these:

- **Restore the branch.** Push the old head to `<branch>`.
- **Start the unit over.** Use `l4 restart` (the procedure below). The restart has no old branch to read. It cuts the
  new branch from `<base>`, and the unit folder is the folder on `<base>`.

**A rewritten unit branch.** The run stops with exit 1. The log says `<branch> was rewritten on the forge (its head no
longer contains this run's last push); the harness never forces`: someone force-pushed the branch, so its head does not
contain what the run pushed last. This is not a branch that only moved forward (a person's push of new commits, see
[7.12](#712-red-job-exit-1-2-or-3)). The harness neither merges nor overwrites a rewritten branch, and the run's
commits since its last push stay on the runner. It is a person's decision: restore the branch (push the old head to
`<branch>`), or start the unit over with `l4 restart` as above.

**Restart a unit**

> **CAUTION:** A restart replaces the branch `<branch>`. The harness first keeps the old head as the ref
> `refs/l4/attempts/<framework>/<name>/<n>`. The harness never deletes this ref. Do not delete it.

> **CAUTION:** A restart does not keep the ledger, `verification.md`, the evidence and the fix units of the old branch.
> It keeps the unit folder (the spec, `questions.md` and `feedback.md`). The task boxes are as `<base>` has them. All
> tasks run again.

> **NOTE:** After a restart the old attempt's verdict questions read `superseded by restart` in `questions.md`, whether
> they were answered, consumed or open, and so does every open question of another kind (from 0.4.46; the event
> `unit.restarted{superseded_questions}` lists them). A verdict judged the old attempt's code and evidence, and the new
> attempt's ledger names no question of it, so a carried-over answer would never be consumed; on 0.4.45 and earlier it made
> the unit verify again on every run. The new attempt asks its own verdict questions, with new ids, and you answer those.
> An answered technical question stays: it is a decision the new attempt keeps. A verdict question that no round of the
> current attempt raised (an older restart left it, or a person wrote it) is *stale*: `l4 questions list` shows it as
> `<unit> Q-NNN stale …` with the line `stale: raised by an earlier attempt; the next round asks again`, it does not hold
> the unit, and the next round asks its criterion again, in a new question that supersedes it (`superseded by Q-NNN`).
> Answering a stale question settles nothing, and `l4 questions answer` on one prints `Q-NNN is stale: raised by an earlier attempt; the
> next round asks its criterion again`. A unit that already looped on such answers stops at its next run on 0.4.46.

1. Do the steps of section 5, with the token.
2. Make sure that no run works on the unit.
3. Push the spec corrections that you want to `<branch>`, if the branch exists. The restart takes the unit folder from
   the branch.
4. Start the unit over:

   ```sh
   l4 restart --unit <unit> --reason "<why>"
   ```

5. Read the output. It says `<unit> restarted attempt <n>`, the attempts ref, and the PR that the command closed.
6. Read the last line of the output:
   - `run started on <base>`: a run works on the unit now.
   - `start a run with: …`: the forge did not start a run. Do the command in the line.
7. If you do not want a run now, add `--no-run` to the command. Start a run later (section 6).
8. Make sure that `l4 plan --unit <unit>` shows `implement`. The next run opens a new PR.

The command refuses an unstarted unit, a `merged` unit and a locked unit (exit 2). It fails with exit 1 and the message
`the branch moved: run l4 restart again` when a person pushed to the branch during the restart. The branch, the PR and
the refs are then as they were. Do the command again. If the harness cannot close the old PR, the restart still
succeeds. The log then says `close it by hand`. Close the PR in the forge.

A merged change gets a follow-up unit ([feedback.md](feedback.md)), not a restart.

**The label: `l4:restart`**

1. Make sure that you are a member, and that you are not the user of the forge token.
2. Add the label `l4:restart` to the PR. The PR is open, or it is the closed PR of an `abandoned` unit.
3. Start a run on `<base>` (section 6), or wait for the schedule.
4. Make sure that the log of that run has
   `[l4] sweeper: <unit>: started over by a member's l4:restart label (event <n>): attempt <n>`. The same run then
   implements the unit again.

If the harness refuses the label, the note shows the reason and the command that works (see the label procedure in
[7.2](#72-halted), step 8).

### 7.14 Change the spec of a unit that has a branch

Change the spec on the unit branch `<branch>`. A push to `<branch>` re-enters the unit by itself. You do not use a
command. The CI triggers do not change: a push to `<base>` or to a branch with the prefix of `forge.branch_prefix`.

**Which files count:** a file in the unit folder, except these:

- the folder `.l4/` and the file `verification.md` (the harness owns them);
- `questions.md` (use the answer procedure, [7.1](#71-awaiting_human-a-question-waits-for-you));
- `feedback.md` (use `l4 feedback`, [feedback.md](feedback.md)).

A fix-unit folder `<name>-fix-<n>` does not count. A change outside the unit folder does not count.

**What happens:**

- The unit goes to `implementing` at the next run, from these phases: `intake`, `ready`, `implemented`, `verifying`,
  `verified`, `awaiting_human`, `clarifying`, `halted` and `escalated`.
- The ledger gets `unit.retried` with the reason `spec edited`. `l4 plan` shows `spec edited after <phase>`.
- A unit in `in_review` goes to `implementing` as before (`spec_edit_after_handoff`,
  [7.5](#75-in_review-the-pr-is-ready)).
- A unit in `fixing` takes the edit when its fix unit ends.
- A unit that is escalated at the fix-round or the feedback limit gets one round of that kind, one time for each head.
- A unit in `implementing` reads the new spec in the next run. It needs no phase change.

**Kiro units:** if you change an acceptance criterion in `requirements.md`, the harness opens the tasks that cite it
(`_Requirements:_`) again. It sets them to `[ ]` with their parent tasks. It does this in a commit
`chore(<name>): reopen tasks <keys> for changed requirements <ids> [skip ci]`. The tasks then run test-first. The
harness compares the text after it normalises the spaces. A line that you only wrap again changes nothing. A criterion
that you add or remove counts as changed.

**OpenSpec units:** the harness opens no task again. The verifier judges the changed scenarios. Each criterion that is
not met becomes a fix task, one round later.

> **CAUTION:** A spec push starts agent work at once. If your edit is not finished, add `[skip ci]` to the commit
> message. Push again, with no `[skip ci]`, when the edit is complete. The next run reads all commits.

> **CAUTION:** A spec edit on `<base>` does not reach the unit. It reaches the unit at the next base merge of a
> verification. Make the edit on `<branch>`.

1. Switch to `<branch>`.
2. Pull.
3. Change the spec files in the unit folder.
4. Commit. Add `[skip ci]` to the message if the edit is not finished.
5. Push.
6. Make sure that `l4 plan --unit <unit>` shows `implement` with the reason `spec edited after <phase>`.

To go on at once from your computer, use `l4 retry`. It fetches before it reads the branch, and it sends a halted or an
escalated unit to `implementing` also.

> **NOTE:** From 0.4.45, `l4 run --unit` on your computer fetches the unit refs before it reads the unit, so an edit that
> you pushed from another computer is seen. Before 0.4.45 a stale local ref could miss it, and the way was `l4 retry` or a
> fetch first. With `--no-fetch` the command reads your local refs and can miss the edit.

### 7.15 Use a separate base branch (for example `l4/main`)

Use this when the specs that the harness builds go to their own branch, and `main` receives only what a person
promotes. The harness then cuts unit branches from that branch and opens their PRs to it.

1. Create the branch from `main`, for example `l4/main`, and push it.
2. On that branch, set `forge.base_branch: l4/main` in `.l4/config.yaml`.
3. Run `l4 upgrade`. `--harness-ref` takes a tag or a branch; a commit sha goes to `--harness-commit` (40 hex
   characters), and the refusal `names no tag or branch` says so.
4. Commit the changed config and CI file, and push them to `l4/main`.
5. On GitHub, also copy `.github/workflows/l4.yml` to `main`, and push it.

   GitHub starts the schedule and a dispatched run only from the file on the default branch. Copy the file again
   after every `l4 upgrade`: a stale copy runs the old pin. A run with a pin other than the base's does no work and
   prints a warning that names both commits (doctor row `CFG-008`).

   From 0.4.19, such a stopped run relays: before it reads the configuration, it starts `l4.yml` once on the base (when
   the base may have work and no other run of it is queued or running there), so the schedule keeps moving the plan.
   The stopped run executes the default branch's harness, so you must copy .github/workflows/l4.yml to the default
   branch once (or promote the base): until that copy pins 0.4.19 or later, its scheduled runs cannot relay. The run
   on the base warns while the default branch's copy is behind or missing, and `l4 upgrade` reminds you.
6. Run `l4 setup github`. It adds `main` to the deployment branches of the environment `l4` (a job that runs on the
   default branch cannot read the environment's secrets otherwise), and it checks that `main` has the workflow file.
   Run it after the file from step 5 is on `main`: until then the dispatch answers 404 and the row is `FAILED`.
7. Merge a spec into `l4/main` to start its unit.
8. Promote `l4/main` to `main` with a PR, when you are ready.

> **CAUTION:** Merge `main` into `l4/main` after each change on `main`. If you do not, the base merge of verification
> can find conflicts (7.7).

> **CAUTION:** After you move the pin with `l4 upgrade`, a push to an open unit branch still runs the harness that
> the unit branch pins. The new pin reaches that branch when verification merges the base into it. To use the new
> harness at once, start a run on the base branch (section 6).

> **NOTE:** The scheduled run on GitHub runs on `main`, and it checks out `l4/main` for the work. It restores the tool
> caches, but only a push to `l4/main` saves them.

### 7.16 Set up a GitLab project: empty pipelines and the bot's level

Run `l4 setup gitlab --project <group/name>` after the adoption commit is on the base branch. Read the rows it prints.

**The project's own jobs.** The row `.gitlab-ci.yml on <base>` lists the jobs of the project on a scheduled pipeline
of the base branch: `run: …; skip: …`, and `unknown: …` for a job that `l4` cannot decide. `l4` reads `rules`, `only`,
`except`, `when` and `workflow: rules`. An unknown variable, `changes` or `exists` makes a job unknown.

**An empty pipeline.** GitLab refuses a pipeline when all its jobs are in the stages `.pre` or `.post`
(`pipeline would have been empty`, HTTP 400). The job `l4` is in `.post`. If the other jobs of the project do not run
on a schedule, an api pipeline or a push to a unit branch, the harness cannot start a pipeline: the adoption check
and each scheduled run fail before a job starts.

- The row `WARN pipeline` (and the doctor row `CI-007`) names the pipeline source and the branch. It appears when no
  project job in a normal stage runs, and none is unknown.
- The row `WARN workflow:rules` appears when `workflow: rules` create no such pipeline at all. Change the rules. A job
  cannot fix this.
- `l4 init --ci gitlab` adds the job `l4-pipeline-anchor` when it edits an existing `.gitlab-ci.yml` and the project
  jobs would skip those pipelines. The job is in a normal stage, uses the runner tags, and only prints a line. Its
  `rules` select the sources schedule, api, trigger and web, and the pushes to `<forge.branch_prefix>` branches. If
  the file was edited before, add a job of this kind by hand.
- Remove the anchor job only if a job of your own runs on those pipelines.

**A deploy job on the harness's pipelines.** Every harness run on GitLab is a pipeline of the base branch (a schedule,
or an api pipeline), so a project job that deploys on the base branch (`only: [<base>]`, no rule for the source) runs
on each of them, for example every 30 minutes. The row `WARN deploy jobs` (and the doctor row `CI-008`) names such a
job: one that names an environment it starts, or is in a deploy stage, and starts without a person. Exclude it from
those pipelines: `except: [schedules, api, triggers, web]`, or a rules item
`- if: '$CI_PIPELINE_SOURCE =~ /^(schedule|api|trigger|web)$/'` with `when: never` before its other items.

**The level of the bot.** `l4 setup gitlab` creates the token `l4-bot` as a Developer. It creates it as a Maintainer
when `forge.merge_policy` is `auto` and the base branch accepts merges from Maintainers only: a Developer token cannot
merge there. The row `INFO token l4-bot` says so. A Maintainer can also push to each branch that is protected for
Maintainers.

- GitLab does not change the role of a bot. If `l4 setup gitlab` keeps a Developer token in this case, it prints
  `WARN token l4-bot id=<id>`. Run `l4 setup gitlab --project <group/name> --rotate --revoke-old` to make a Maintainer
  token. Or set `forge.merge_policy: human` and merge the PRs yourself.
- If the base branch accepts merges from no one, the row `WARN protected branch <base>` says so. Allow Maintainers (or
  Developers) to merge, or set `forge.merge_policy: human`.

## 8. How to retry something

| I want to | Do this |
|---|---|
| Run the harness again now | Start a run on `<base>` ([section 6](#6-start-a-run)). |
| See what a run would do, with no change | `l4 run --dry-run` ([10.4](#104-commands-for-operation)). |
| Run a red job again | Use **Re-run jobs** (GitHub) or **Retry** (GitLab). It uses the commit of the first run. After you push a correction to `<base>`, start a new run. |
| Retry a task that used all its attempts | The unit is `halted`. Correct the cause, then `l4 retry` or the label `l4:retry` ([7.2](#72-halted)). |
| Give an escalated unit more fix rounds | `l4 retry … [--rounds <n>]`, or the label `l4:retry` ([7.3](#73-escalated)). |
| Give an escalated unit more feedback rounds | `l4 retry … [--rounds <n>]`, or the label `l4:retry` ([7.3](#73-escalated)). |
| Try an escalated unit again after a repeated failure | Change something, then `l4 retry`. A retry with no change fails again ([7.3](#73-escalated)). |
| Verify a unit in review again | `l4 retry --unit <unit> --reason "<why>"` ([7.5](#75-in_review-the-pr-is-ready)). |
| Close the fix unit of a `fixing` unit that waits on a question no answer can settle | Upgrade the pin first, then `l4 retry --unit <unit> --reason "<why>"`, then answer the hold ([7.1](#71-awaiting_human-a-question-waits-for-you), the procedure of the fix unit; L4-VER-095). |
| Continue a unit that waits for capacity | Correct the cause, then `l4 retry`, or start a run ([7.4](#74-waiting_capacity-no-agent-is-available)). |
| Continue after I answered a question | Push the answers ([7.1](#71-awaiting_human-a-question-waits-for-you)). The push starts a run. |
| Change the spec of a unit | Change the spec on `<branch>` and push ([7.14](#714-change-the-spec-of-a-unit-that-has-a-branch)). |
| Start a unit over | `l4 restart --unit <unit> --reason "<why>"`, or the label `l4:restart` ([7.13](#713-a-pr-closed-without-a-merge-or-a-deleted-unit-branch)). |
| Continue a unit whose PR a person closed | Open the PR again, or start the unit over ([7.13](#713-a-pr-closed-without-a-merge-or-a-deleted-unit-branch)). |
| Try an archive again | `l4 retry --unit <unit> --reason "<why>"`, or `l4 archive --unit <unit> --retry` ([7.6](#76-after-the-merge)). |
| Use a refused operator label again | Do the command that the note names. Or a member removes the label and adds it again ([7.2](#72-halted)). |
| Continue a delivery plan that stopped | Find the stop reason, then do the action of the table in [12.3](#123-procedure-a-plan-is-stopped). |
| Continue after a cancelled run | Start a run ([7.10](#710-cancelled-or-timed-out-run-exit-16)). |

## 9. What your push does

| Your push | Result | Does a run start? |
|---|---|---|
| A commit to `<branch>` when the unit is `in_review`, outside the unit folder | The unit goes to `verifying`. | Yes |
| A change to the unit folder when the unit is `in_review` (spec, `tasks.md`, `questions.md`, `feedback.md`) | The unit goes to `implementing`. | Yes |
| A change to the spec files of the unit folder in another phase that is not finished ([7.14](#714-change-the-spec-of-a-unit-that-has-a-branch)) | The unit goes to `implementing` at the next run. A halted or escalated unit also. | Yes |
| Answers in `questions.md` when the unit is `awaiting_human` | The unit moves when the answers free a task. | Yes |
| `feedback.md` before the hand-off | The items wait for the next verification. | Yes |
| A push to a `halted` branch that changes no spec file | The unit stays `halted`. The log tells you to add `l4:retry` or to run `l4 retry`. | Yes, but the unit does not continue |
| A push to `<base>` (a merge also) | The harness examines merges, archives and new units. | Yes |
| A commit message with the text `L4-Run:` (the newest commit of a push to a branch other than `<base>`) | Nothing. | **No** |
| A commit message with `[skip ci]` or `[ci skip]`, or `git push -o ci.skip` (GitLab) | Nothing now. The next run reads the commit. Use it for an edit that is not finished. | **No** |
| The label `l4:retry`, `l4:resume` or `l4:restart` | The next run acts on the label. | **No** |
| `l4 retry` or `l4 restart` | The command acts at once. Its commit has `[skip ci]`, so the push starts no run. The command starts a run itself, unless you add `--no-run`. | By the command |
| `l4 resume` | The command resumes the unit at once. | **No** |

> **NOTE:** The CI file uses `forge.base_branch` and `forge.branch_prefix` from `.l4/config.yaml`. After you change
> one of them, run `l4 upgrade` and commit the changed CI file.

## 10. Reference

### 10.1 Exit codes

On GitHub, each code except 0 and 10 to 13 gives process exit 1. Read the real code in the annotation
`::error::l4 exit <n> (<name>): …`. On GitLab, read the line `l4 exit <n>`.

| Code | Name | Meaning | GitHub job | GitLab job | What to do |
|---|---|---|---|---|---|
| 0 | `ok` | Done, or nothing to do. | Green | Green | Nothing. |
| 1 | `internal_error` | A harness defect or an infrastructure problem. | Red | Red | [7.12](#712-red-job-exit-1-2-or-3) |
| 2 | `usage_error` | Incorrect arguments or configuration. | Red | Red | [7.12](#712-red-job-exit-1-2-or-3) |
| 3 | `doctor_failed` | The environment is not ready. | Red | Red | [7.12](#712-red-job-exit-1-2-or-3) |
| 10 | `continue` | Progress. More work is necessary in a next run. | Green, blue notice | `failed (allowed)` | Nothing. |
| 11 | `awaiting_human` | A question waits for a person. | Green, yellow warning | `failed (allowed)` | [7.1](#71-awaiting_human-a-question-waits-for-you) |
| 12 | `waiting_capacity` | No agent of a necessary role is available. | Green, yellow warning | `failed (allowed)` | [7.4](#74-waiting_capacity-no-agent-is-available) |
| 13 | `halted` | A breaker stopped the unit, or the unit escalated. `l4 run --unit` on a stopped unit also exits 13. | Green, yellow warning | `failed (allowed)` | [7.2](#72-halted), [7.3](#73-escalated) |
| 14 | `rejected` | The spec is not correct, or no spec framework was found. | Red | Red | [7.8](#78-rejected-unit-exit-14) |
| 15 | `regression` | `l4 eval --compare` found a regression. | Red | Red | Examine the scorecard. |
| 16 | `cancelled` | A signal stopped the run. The run pushes nothing after the signal. | Red | Red | [7.10](#710-cancelled-or-timed-out-run-exit-16) |

When a run works on more than one unit, the exit code is the most severe one, in this sequence:
1, 16, 2, 3, 14, 15, 13, 11, 12, 10, 0.

> **NOTE:** Exit 13 does not always mean the phase `halted`. Exit 13 also comes from a secret found during
> verification, and from `l4 archive` after a recorded archive failure. On GitLab, read `L4_PHASES` in `l4.env`, or
> `phase_after` in `outcome.json`. On GitHub, read the phase in the `l4 status` step of the job log.

### 10.2 Labels

| Label | Who sets it | Meaning |
|---|---|---|
| `l4:<phase>` | Harness | The phase of the unit, for example `l4:halted` or `l4:in_review`. One at a time. |
| `l4:needs-answers` | Harness | The unit has open questions. |
| `l4:needs-person` | Harness | The delegate escalated an open question of the unit and no person has answered it ([7.1](#71-awaiting_human-a-question-waits-for-you)). It goes when no escalated question of the unit is open. `l4 setup github` creates it with the other labels. |
| `l4:retry` | A member who is not the user of the forge token | Continue a unit in `halted`, `escalated` or `waiting_capacity`, like `l4 retry`. For an escalation at a limit, it adds one round. The harness removes it after use. |
| `l4:resume` | A member who is not the user of the forge token | The same as `l4:retry`. |
| `l4:restart` | A member who is not the user of the forge token | Start the unit over, like `l4 restart`. The PR is open, or it is the closed PR of an `abandoned` unit. |

The prefix `l4:` comes from `forge.labels_prefix`. The note and the log of the harness name the labels with the prefix
that you set. Each run that sets the phase labels of a PR also creates the three operator labels. `l4 setup github`
creates `l4:resume` only. `l4 setup gitlab` creates no labels.

### 10.3 Headings of the note

| Heading | Meaning | Procedure |
|---|---|---|
| `### Halted: <detail>` | A breaker stopped the unit. The note names `l4 retry` and the label. | [7.2](#72-halted) |
| `### Abandoned: the merge request was closed without a merge` | A person closed the PR. The note names `l4 restart` and the label. | [7.13](#713-a-pr-closed-without-a-merge-or-a-deleted-unit-branch) |
| `### Escalated: <detail>` | Verification failed, and the harness cannot continue alone. The note names `l4 retry` and the label. | [7.3](#73-escalated) |
| `### Escalated: the verifier failed this unit and it cannot be fixed automatically` | The findings of the last round. It comes after the heading above. | [7.3](#73-escalated) |
| `### Waiting for you: a human answer` | Questions wait for you. With `(fix unit …)`, they are in the fix unit, and the unit stays in `fixing`. | [7.1](#71-awaiting_human-a-question-waits-for-you) |
| `### Waiting for capacity` | No agent is available. | [7.4](#74-waiting_capacity-no-agent-is-available) |
| `### Base merge needed` | The merge of `<base>` into `<branch>` has conflicts. | [7.7](#77-base-merge-conflict) |
| `### Re-verifying after the hand-off` | A commit after the hand-off, or red CI. The unit goes back to `verifying` or to `implementing` (the note says which). | [7.5](#75-in_review-the-pr-is-ready) |
| ``### The `l4:resume` label was not honoured`` | The harness refused an operator label (`l4:retry`, `l4:resume` or `l4:restart`). The heading keeps the old text. The reason follows, with the command that works. | [7.2](#72-halted) |
| `### The Kiro done-gate did not pass after the merge` | A required Kiro task is not done on `<base>`. | [7.6](#76-after-the-merge) |
| `### Your feedback` | The state of each feedback item. | [feedback.md](feedback.md) |
| `Nothing is waiting for a human answer.` | No question waits for a person. It does not show who must act: in `in_review` a person merges, and after a label a person starts a run. | — |

### 10.4 Commands for operation

| Command | What it does | Changes state |
|---|---|---|
| `l4 status [--unit <unit>] [--json] [--no-fetch]` | Fetches first (from 0.4.45). Shows the phase and the cause of each unit. With `--unit`, it shows `Cause:`, `Or:`, `Retry note:` (a unit halted on `max_task_attempts`) and `Next:`. `--json` shows the full state. | No |
| `l4 plan [--unit <unit>] [--json] [--no-fetch]` | Fetches first (from 0.4.45). Shows the next action of each unit, and why. | No |
| `l4 plan --sweep` | Records merges, archives, CI results, closed PRs and operator labels. CI runs it. | Yes |
| `l4 doctor [--ci] [--live] [--fix]` | Examines the environment, the config and the agents. Without `--ci`, the row LOCAL-001 warns when `l4 run` and `l4 verify` will refuse on this computer ([5](#5-prepare-your-computer-for-l4-commands)). | `--fix` installs tools |
| `l4 retry --unit <unit> --reason <text> [--rounds <n>] [--no-run]` | Continues a unit in `halted`, `escalated`, `waiting_capacity` or `in_review` at once, and starts a run. For a merged unit, it is the archive retry. For a unit halted on `max_task_attempts`, the reason is also the implementer's note for that task (at most 300 characters) and the command prints a `note:` line. | Yes |
| `l4 restart --unit <unit> --reason <text> [--no-run]` | Starts a unit over on a new branch, keeps the old head as a ref, closes the old PR, and starts a run. | Yes |
| `l4 resume --unit <unit> --reason <text> [--extend-fix-rounds <n> \| --extend-feedback-rounds <n>] [--no-fetch]` | Resumes a halted or escalated unit at once. It starts no run. Use `l4 retry`. The reason is a note in the same way as for `l4 retry`. | Yes |
| `l4 archive --unit <unit> [--retry] [--no-fetch]` | Runs the archive or the done-gate of a merged unit. | Yes |
| `l4 feedback add\|list\|show\|submit\|withdraw` | Writes or shows feedback items. | Edits `feedback.md` only |
| `l4 probe [<profile>] [--role <role>] [--no-cache]` | Examines the availability of agent profiles. With `--no-cache`, it clears the wait time of the profile on that runner when the probe passes. | See the description |
| `l4 ci start [--if-idle <duration>]` | Starts the harness's CI run on the base branch only when no run of the harness is queued or running on any branch and, with `--if-idle`, the last one ended at least that long ago. Exit 0 started, busy or recent; 3 no token, refused or the forge cannot tell; 2 bad duration ([6](#6-start-a-run)). | A run |
| `l4 ci watch` | Follows a pipeline or a run to its end. It needs a token in `GITLAB_TOKEN` or `GH_TOKEN`, or `--auth-env <variable>`. | No |
| `l4 run --dry-run [--no-fetch]` | Shows what a run would do. It fetches the unit refs first (from 0.4.45). It starts no lease, worktree or agent, and it pushes nothing. It writes the prompts to `.l4-out/dry-run/`. The last line is `would exit <n>`. The exit code is 0. | No |
| `l4 run [--unit <unit>] [--no-fetch]` | Runs units. CI runs it. On a halted or escalated unit, `--unit` exits 13 and changes nothing. On your computer it first checks that a sandbox can be selected and exits 3 with nothing recorded when none can ([5](#5-prepare-your-computer-for-l4-commands)). | Yes |
| `l4 questions [list] [--unit <unit>] [--json]` | Lists the open questions of a unit and its fix units, or of every unit that has a branch. It reads `origin`, not your work tree. | No |
| `l4 questions show Q-NNN --unit <unit> [--json]` | Shows one question, what `accept` would take, and the frozen test paths it would unfreeze. | No |
| `l4 questions accept Q-NNN --unit <unit> [--no-push]` | Takes the suggestion of the clarifier as the answer. It commits to the unit branch and pushes. `--no-push` shows the change and writes nothing. | Yes: `questions.md` on the unit branch |
| `l4 questions answer Q-NNN --unit <unit> --text <text> [--replace] [--no-push]` | Writes your answer. It commits to the unit branch and pushes. `--text -` reads standard input. `--replace` replaces the answer of an answered verdict question and keeps the old one in a comment ([7.3.1](#731-escalated-with-no-convertible-finding)). | Yes: `questions.md` on the unit branch |
| `l4 yolo check\|review\|activate\|status\|cancel\|resume\|report <plan-id>` | Operates a delivery plan ([section 12](#12-delivery-plans)). `check`, `status` and `report` only read. | The others: yes |
| `l4 contracts check [--json] [--source-dir <id>=<path>]` | Compares each copied contract with its source ([10.11](#1011-contract-files-copied-from-another-repository)). | No |
| `l4 contracts accept <id> --reason <text> [--source-dir <id>=<path>]` | A person records the present differences. | Yes: `.l4/contracts/<id>.json` |
| `l4 verify --unit <unit>` | Runs only the verification of an `implemented` or `verifying` unit. It also accepts an `awaiting_human` unit when all verdicts are answered. | Yes |

These commands and options are not available in 0.4.63. `l4 --help` marks each with `(not yet implemented)`. They stop
with exit 2: `l4 unlock`, `l4 status --rebuild`, `l4 resume --extend-iterations`, `l4 resume --extend-cost`,
`l4 run --time-budget`, `l4 verify --dry-run`.

### 10.5 Files

| File | Where | Can a person edit it? |
|---|---|---|
| `questions.md` | Unit folder, on `<branch>` | Use `l4 questions` ([7.1](#71-awaiting_human-a-question-waits-for-you)). Or edit the `### Answer` and the `- **Status:**` line of a question. |
| `feedback.md` | Unit folder, on `<branch>` | Use `l4 feedback`. |
| Spec files and `tasks.md` | Unit folder | Yes. A change sends the unit to `implementing` ([7.14](#714-change-the-spec-of-a-unit-that-has-a-branch)). |
| `verification.md` | Unit folder, on `<branch>` | **No.** The harness writes it at each round. |
| `.l4/ledger/*.jsonl` | Unit folder, on `<branch>` | **No.** A change can make the unit `corrupt`. |
| `.l4/evidence/round-<n>/` | Unit folder, on `<branch>` | **No.** The record of each round. |
| `.l4/fix.json`, `.l4/followup.json` | Fix unit or follow-up unit folder | **No.** |
| `ledger-pending/*.jsonl` | Lock ref `refs/l4/locks/<framework>/<name>` | **No.** |
| `.l4/config.yaml` | Project root, on `<base>` | Yes. Run `l4 upgrade` after you change `ci.*`, `forge.base_branch`, `forge.branch_prefix`, `forge.token_env`, `roles` or `profiles`. |
| `.l4/contracts/<id>.json` | Project root | **No.** `l4 contracts accept` writes it. Commit it. |
| `.github/workflows/l4.yml`, `.l4/ci/l4.gitlab-ci.yml` | Project | **No.** `l4 upgrade` writes them. |

### 10.6 A Kiro judge, clarifier or readiness reviewer

A `kiro-cli` profile can be in `roles.judges` and `roles.clarifier` (and so serves the plan-readiness review and the
`s1_judge` stand-in). It needs harness 0.4.19 and kiro-cli 2.32.0, the pin from 0.4.20 (a Kiro CLI 3 is refused). It runs a harness agent with
no tools, from a private `KIRO_HOME`, in an empty folder, with the prompt on standard input and no trust flag. The
delegate role takes it with its own read agent (7.1). A `kiro-cli` implementer's hello now also uses that agent
with `--v2` and `--model auto`, measured on kiro-cli 2.32.0: set `min_version: 2.32.0` on every `kiro-cli` profile,
implementers included (the CFG-011 warning covers judges and clarifiers only).

```yaml
profiles:
  kiro-auto:   {adapter: kiro-cli, auth: api_key, min_version: "2.32.0"}                   # no model: auto
  kiro-sonnet: {adapter: kiro-cli, auth: api_key, model: claude-sonnet-5.5, vendor: anthropic, min_version: "2.32.0"}
roles:
  judges: [kiro-auto]
```

| Profile | What runs | Its vendor for the independence rule |
|---|---|---|
| no `model`, or `model: auto` | `--model auto` (also for an implementer, and for the hello) | **Routed**: every maker Kiro may route it to, listed by `l4 probe` as `auto: anthropic, minimax, zhipu (listed)`. A `vendor:` is ignored. |
| a pinned `model` | that model | The maker of the model (`claude-` anthropic, `gpt-` openai, `gemini-` google, `deepseek-` deepseek, `glm-` zhipu, `minimax-` minimax, `qwen` alibaba, `kimi-` moonshot). A `vendor:` that says otherwise stops the load: `vendor contradicts the model: <model> is made by <vendor>`. Fix: delete `vendor:`, or set the maker. |

- **Independence.** A Kiro judge on a Claude model is not independent of a Claude Code implementer, and a Kiro judge on
  `auto` is not independent of a Claude, GLM or MiniMax implementer (they are among the models `auto` may use).
  `auto` is independent of a DeepSeek, OpenAI or Google implementer. The unit then waits with `no independent
  verifier`, and no judge is called. Two `auto` profiles (a Kiro implementer and a Kiro judge, both with no model) are
  never independent: pin a model on one side. The verdict says `independence: routed (unverified): kiro-auto routed:
  anthropic, minimax, zhipu (auto), …`. **Pin a model to make the served model checkable**: when Kiro's session file
  names the model that served an `auto` call, the verdict says `kiro-auto anthropic (served claude-sonnet-5.5)`, and a
  served model of the implementer's vendor drops the verdict (`model_mismatch`) and asks the next judge. A pinned model
  that Kiro could not set is a `model_mismatch` too. A pinned id the account does not have fails the hello (kiro-cli
  2.32.0 reports a `runError` at stage `prompt`, not a warning): the profile is skipped, and the skip line ends with the
  CLI's own message, redacted (`hello: kiro-cli reported runError (prompt): …`). Fix the `model:` in the profile.
- **`l4 doctor` CFG-011 (warn, never an error).** It prints one line per Kiro judge or clarifier profile. The line says
  `tool-less harness agent, prompt on stdin, no trust flag`, then `model <m> (<vendor>)`, or `model auto, routed to
  <vendors> (listed <date> | built-in)`. `listed` is the set the profile's last probe recorded; `built-in` is the
  2026-10-19 list (`anthropic`, `minimax`, `zhipu`), used when the listing failed, and `built-in (no listing recorded
  yet)` says that no probe of the profile has run yet (a fresh runner: doctor runs before the probe).
  Warnings and fixes: `options.agent is ignored here` (a judge always runs its own agent: delete `options.agent`);
  `the judge invocation was measured on kiro-cli 2.32.0` (set `min_version: "2.32.0"`). A note `vendor <v> is ignored:
  auto is routed (set model to pin a vendor)` says that a `vendor:` on a profile with no model does nothing.
- **An implementer with `options.agent` and no model** now runs `--model auto`, which overrides the model named in that
  agent file. To keep the model, name it in the profile.
- **Credits.** A Kiro judge or clarifier call is metered in plan credits, never in dollars: `verify.judge` has `credits`,
  and the ledger has `budget.cost{credits, credits_source: kiro.stream, role: judge|clarifier}`. The unit's dollar cost
  does not change.
- **Auth fallback.** A key or login that Kiro rejects (`bearer token … invalid`, `not logged in`, `Invalid token` on
  `/usage`, a browser login that cannot open) ends the call as `auth`, not as an error: the profile cools with kind
  `auth` and the next judge in `roles.judges` answers. Fix the secret `KIRO_API_KEY` (or the login on a self-hosted
  runner), then `l4 probe <profile> --role judges --no-cache`. An agent that is not found, or a missing prompt, stays an
  error with its stage in the detail.
- **Slow probe steps.** On a GitHub-hosted runner a Kiro hello takes 25 to 28 s and its `/usage` and model listing 23 to
  30 s. The `quota` and `auth` calls of a `kiro-cli` profile wait at least 90 s (never more than
  `availability.probe_timeout`, 60 s by default), so the default `availability.probe_step_timeout` of 20 s needs no
  change. Raise `availability.probe_timeout` to 90 s or more to give those calls the whole 90 s. A step of a second or
  more shows its time (`quota 44.3% used (credits) 27.1s`, and in doctor `(hello 25390 ms; quota 27100 ms)`).
- **kiro-cli 3.0** makes the V3 engine the default. The judge pins `--v2` and a run on another engine is an error. Keep
  `min_version` below 3.0 until the harness records 3.0.

### 10.7 Agent CLI versions

L4 chooses the version of every agent CLI it installs. The pins are in the harness catalog: Claude Code, Codex,
OpenCode 1.x, `kiro-cli 2.32.0`, Copilot CLI `1.0.102` (experimental, [10.8](#108-a-github-copilot-cli-profile)) and `opencode2 2.2.6`, which only a `cli_major: 2` profile installs ([10.9](#109-opencode-v2)). `l4 doctor` prints them, and the agent-CLI cache key changes when one moves (it moved once with the first Copilot pin and with each move of the `opencode2` pin).

- **Doctor ENV-015 (warn).** It compares each agent CLI that a role chain uses with its pin and names both versions,
  the path and the command: `kiro-cli 2.33.0 at ~/.local/bin/kiro-cli, pinned 2.32.0`. It never fails a run.
- **In CI.** `l4 doctor --ci --fix` replaces a CLI of another version with the pin and checks that the install
  reports exactly the pin. A GitHub-hosted runner therefore always runs the pins.
- **On your machine.** `l4 doctor --fix` (without `--ci`) replaces only a CLI below its `min_version`. A CLI that
  meets `min_version` is kept, and ENV-015 names the command to move it. A Kiro CLI 3 is left alone: the fix is named,
  nothing is replaced.
- **Hold one CLI at another version.** Set `ci.cli_versions` to a version of the same major, for example
  `ci: {cli_versions: {kiro-cli: "2.28.0"}}`. A Kiro version works only when the harness holds its digests (2.27.1,
  2.28.0, 2.32.0). The key changes the agent-CLI cache key. With the setup action (`harness.delivery: action`) the
  action's cache holds that version; on a template without the action every run installs it again. Move your harness
  pin to 0.4.20 before you add the key, or an older harness refuses the key. ENV-015 notes an override that equals
  the pin: remove it.
- **No self-update.** No agent CLI that L4 starts updates itself. On a self-hosted runner `prereqs.sh` PRQ-21 turns
  the background update off for the runner user's Claude Code and Kiro.
- **macOS.** L4 installs no Kiro CLI there: `l4 doctor` names the pinned disk image and its sha256.

Errors you may see:

| Message | Fix |
|---|---|
| `kiro-cli 3.0.0 is Kiro CLI 3; L4 runs Kiro CLI 2: install kiro-cli 2.32.0 …` | Install the pin (CI: `l4 doctor --ci --fix`). Kiro CLI 3 support comes with a later release. |
| `ci.cli_versions: kiro-cli: 3.0.0 is Kiro CLI 3; this harness runs Kiro CLI 2 …` | Use a 2.x version. |
| `copilot 2.0.0 is Copilot CLI 2; L4 runs Copilot CLI 1: install copilot 1.0.102 …` | Install the pin (CI: `l4 doctor --ci --fix`). The harness holds the digest of `1.0.102` only. |
| `ci.cli_versions: unknown agent CLI …` or `ci.cli_versions: <key>: is not a version N.N.N` | Use an adapter name (or `opencode2`) and `N.N.N`. |
| `ci.cli_versions: opencode2: 1.18.34 is OpenCode 1; this harness runs OpenCode 2 …` | Use a 2.x version for `opencode2`. |
| `<archive>: sha256 … does not match the harness's digest …` | A Kiro archive failed its check; nothing was installed. A mismatch can only happen for a version the harness holds. The message ends `do not install it by hand: report it, or hold another version in ci.cli_versions (one the harness holds)`. |
| `<archive>: sha256 … does not match the published …` | A Node archive failed its check; nothing was installed. Run the manual command in the message; if it repeats, report it. |
| `cannot download kiro-cli <v> from prod.download.cli.kiro.dev (HTTP 403): that version may no longer be served …` | The CDN does not serve that version (HTTP 403 or 404). | Hold another version in `ci.cli_versions` (one the harness holds), or report it. |

### 10.8 A GitHub Copilot CLI profile

> **Experimental.** The `copilot-cli` adapter (the GitHub Copilot CLI, binary `copilot`) is in no default role chain
> and no `l4 init` output names it. It is built from a spike, from runs against a local model and from one live
> recording on the GitHub-routed path, made on a Copilot Free account (`docs/live/copilot-cli`). What that
> recording could not show is in the last item.

It serves the implementer, the judges, the clarifier, the plan-readiness review and the delegate. A judge, a clarifier
and a readiness review run with no tool (`--available-tools=l4_no_tools`, an unknown name, so the model is offered no
tool), in an empty folder, with the prompt on standard input. The delegate reads the unit head with `view`, `grep`
and `glob` only. An implementer may write the worktree and run the first word of the gate command. Every run starts from
a private `COPILOT_HOME`, with the repository's custom instructions, the built-in MCP servers, hooks and memory off.

```yaml
profiles:
  copilot:       {adapter: copilot-cli, auth: api_key, model: claude-sonnet-5.5, vendor: anthropic}   # COPILOT_GITHUB_TOKEN
  copilot-auto:  {adapter: copilot-cli, auth: api_key}                                                # no model: auto, routed
roles:
  judges: [copilot]
```

- **The token.** The only credential is `COPILOT_GITHUB_TOKEN`: a fine-grained personal access token (PAT) owned by a
  person, with the **Copilot Requests** permission. A classic `ghp_` token is refused. Create it for a personal account,
  not for an organization. On GitHub store it as a secret of the environment `l4` (`l4 setup github --secret
  COPILOT_GITHUB_TOKEN=COPILOT_GITHUB_TOKEN`); on GitLab, as a masked CI/CD variable. The harness gives it to the
  agent through its credential loader, never through the environment of the job or an argument. It also never hands over
  `GH_TOKEN` or `GITHUB_TOKEN`. Put no token in the config, a file or a chat.
- **Whose plan pays.** The token is billed to the **Copilot plan of the person who owns it**: every run, judge call
  and delegate answer uses that person's requests or AI credits. A team's CI that runs on one person's token spends
  that person's allowance. **GitHub's terms say that a single login may not be shared by several people.** If a team
  uses one person's PAT in its CI, the owner of the token decides, and takes the risk of that decision. The harness has
  no way around it: the Actions `GITHUB_TOKEN` with the `copilot-requests` permission is not supported, because the
  job's own `GITHUB_TOKEN` is the forge token and never goes to an agent.
- **Install.** `l4 doctor --fix` installs, when none is there, the pinned Copilot CLI (`1.0.102`) from GitHub's release tarball, after it
  checks the sha256 digest that the harness holds. It never runs the vendor's install script. It then starts
  `copilot --version` once, which makes the CLI extract its package (about 220 MB) into the L4 package cache; every run
  reads that cache, and a cold cache fails the run with a note that tells you to run `l4 doctor --fix`. In CI,
  `l4 doctor --ci --fix` does the same, and replaces a Copilot CLI of another version. On a self-hosted runner,
  `prereqs.sh --with-copilot` (PRQ-22, off by default) does the same. As a person's alternative on your own machine,
  `npm install --prefix <dir> --save-exact @github/copilot@1.0.102` with Node 22 or later gives the same version; the
  harness does not install it that way. A Copilot CLI of another major than 1 is refused (7.4).
- **A judge on `auto` is routed.** A profile with no model (or `model: auto`) runs `--model auto`: GitHub picks the
  model, so the harness cannot know its maker. The profile counts as routed (the vendors of the built-in set), the
  same rule as a Kiro `auto` profile (10.6): it may not judge an implementer whose vendor is among them. **Pin a
  model on a judge** to make the independence check exact. When the stream names the model that served a call, the
  verdict says so (`copilot-auto openai (served gpt-6.1-sol)`).
- **A plan that offers no pinned model.** On a Copilot Free account only `auto` runs: in the recording, `auto` served
  `gpt-6-luna`, and `--model gpt-6-luna` was refused before any billed call. A pinned profile there ends as `error`
  with `model_mismatch: copilot-cli could not set gpt-6-luna (the account does not offer it: pin a model it offers, or
  use auto)`; a judge chain skips and cools it and takes the next independent judge, `l4 probe` skips it with that
  reason, and the delegate escalates it. On such a plan, give every Copilot profile no model. A Copilot delegate
  cannot serve under `delegate.independence: model` there: an `auto` delegate is refused by that rule, a pinned one
  by the account.
- **The rate-limit stop.** The harness never waits for a limit. On the first HTTP 429 in the stream it stops the
  Copilot run, the step ends as `rate_limited`, and the profile cools for `availability.default_cooldown`; the next
  profile of the chain takes the step. The CLI would have waited out the `Retry-After` itself (about 30 s in the
  recorded run); a short per-minute limit therefore costs a profile switch. A 402 (the credits are used up) ends as
  `quota`, and a 401 or 403 as `auth`. Fix an `auth` result with a new token, then `l4 probe <profile> --no-cache`.
  Copilot has no quota query that works without a person, so `l4 probe` skips the `quota` step for it.
- **The denial tripwire.** In prompt mode the CLI never asks: a tool call outside the permission rules ends as
  `denied`, and the agent goes on, with no limit on the turns. After 20 denied calls in a row the harness stops the run
  as `permission_blocked`. If you see it, the agent needs something the rules refuse, for example a command whose first
  word the shell rule does not name (`.venv/bin/python` and `./.venv/bin/python` are different words): change the gate
  command, not the rule.
- **A judge or delegate that calls a tool** gives no reply: the step ends as `error` with `copilot-cli judge called a
  tool (<name>)`.
- **What the live recording could not show.** The exact words of a 402, a 429 and of a session or weekly limit, and
  whether a 429 carries a reset time (none happened); the unit of the AI credits (`totalNanoAiu` is read as credits
  times 10^9, a guess; it follows the tokens of a run, while each user request costs one premium request); the
  served model under a pinned model (the account offered none); the minimum glibc of the Linux build (glibc 2.39
  of `ubuntu-24.04` runs); and whether an instruction file next to a file that the agent views still loads. The
  recording showed that `--allow-tool=write` approves the patch tool of an OpenAI-served model and that Serena runs
  through the `--additional-mcp-config` file with `--allow-tool=serena`. Treat the first runs of a Copilot profile
  as a test, on a dummy repository.

### 10.9 OpenCode v2

OpenCode 2 (`@opencode/cli`, binary `opencode2`) was checked live on `@opencode/cli` 2.2.6 through L4's own probe and
run, with a paid `opencode-go/` key and a free `opencode/` model, in a Linux container with L4's sandbox and on macOS.
A full L4 unit (the openspec-basic fixture's two-task change, `forge.type: local`, `sandbox.mode: bwrap`, implementer `opencode-go/deepseek-v4.1-flash` and judge `opencode/glm-5.3-flash-free`, both `cli_major: 2`) ran from intake to PASS and in_review in a Linux container, once on 0.4.55's adapter and once on 0.4.56 (one run, about 160 s), with the real data home's database untouched. Still watch the `verification.md` of the first unit you run on it in your repository. The rows that
the check did not record sit on named fallbacks (the table at the end). It is in no default role chain and no `l4 init`
output names it. For the output limit of an OpenCode 2 profile, see [10.10](#1010-the-output-limit-of-an-opencode-profile).

OpenCode 2 is a different program under the same name. It rejects `--pure` and `--dir`, starts a shared per-user
daemon unless told not to, ends most good runs without a final `step_finish`, and reports errors in another shape.
So the harness never switches to it by itself. A profile opts in, and `opencode` stays OpenCode 1 for every profile that
does not.

```yaml
profiles:
  oc1:  {adapter: opencode, model: opencode-go/deepseek-v4.1-flash}                         # OpenCode 1, as before
  oc2:  {adapter: opencode, model: opencode-go/deepseek-v4.1-flash, options: {cli_major: 2}} # OpenCode 2
  oc2b: {adapter: opencode, model: opencode-go/deepseek-v4.1-flash, options: {cli_major: 2, steps: {implement: 400}}}
```

- **A profile with a stored login: use a runner user that no OpenCode 1 profile shares.** A v2 profile that logs in
  with a stored login (a subscription or OAuth login on `opencode-go/`, `openrouter/` or another provider, with no
  `auth: api_key`) keeps OpenCode's real data home, which holds the login and `opencode.db`. v2 migrates that user's
  `opencode.db` in place. One trial showed that v1 still ran after v2 had migrated a v1 database [V, one trial]. How
  the two behave together over time has not been checked (U8). Use a separate runner user or an ephemeral runner (a
  GitHub-hosted job), and never the runner that also runs a consumer repository's OpenCode 1 jobs. **This rule applies
  to a stored login only.** A profile with `auth: api_key` and `OPENCODE_API_KEY`, or one on an `opencode/` model,
  gets a private data home per step and never opens the runner user's `opencode.db`. One edge case: a paid `opencode/`
  model that is reached through a login stored by `opencode2 auth login`, under `auth: subscription`, also gets the
  private home, and its hello fails as `auth` with the reason ending `a stored opencode2 login is not used for opencode/ models; set auth: api_key and OPENCODE_API_KEY`. Use `auth: api_key` with
  `OPENCODE_API_KEY` for it.
- **What `l4 doctor --fix` installs.** When a `cli_major: 2` profile is in a role chain, `@opencode/cli@2.2.6` into
  `~/.local/share/l4/npm-opencode2` and one link, `~/.local/bin/opencode2`. It links nothing else from that package,
  because the package also ships a bin named `opencode`. `opencode` stays `opencode-ai@1.18.34`. A regular file at
  `~/.local/bin/opencode2` is never replaced: the action fails and names the path. On a self-hosted runner,
  `prereqs.sh --apply --with-opencode2` (PRQ-20) does the same for the runner user. `l4 doctor` (ENV-004, ENV-015,
  LIVE-005) checks a v2 profile against `opencode2` and major 2. To hold another 2.x version, set
  `ci.cli_versions: {opencode2: "<2.x.y>"}`; a 1.x version there is a load error.
- **Every call is isolated.** Each `opencode2` call gets `--standalone` and a state directory of its own, and sees EOF
  on standard input. The harness never starts `opencode2 debug config`, `serve`, `models` or any command that would
  start the shared daemon. A command of that kind run by hand without `--standalone` starts the shared daemon, which then serves the next client the
  first client's environment.
- **An implementer is offered only the tools L4 names.** Its permissions start with a refuse-all (`*` refused), so
  OpenCode's own tools (`worktree_create`, `worktree_list`, `session_move`, `models`, `execute` and others) and any tool
  a later OpenCode adds start refused. Two tools stay offered: `worktree_remove`, which OpenCode gates with `edit`, and
  `skill`, which OpenCode offers in every mode. The sandbox covers both (its git directory is read-only, and no skill
  is found under L4's isolation).
- **The agent's shell may not run the OpenCode CLI.** `opencode*`, `opencode2*` and `*bin/opencode*` are denied next to
  the git denies. This is a guard, not a boundary: `sh -c`, `env`, `npx`, a variable, a copy of the binary, quoting
  (`"opencode2" api`), a leading assignment (`FOO=1 opencode2`), the prefixes `command`, `exec`, `timeout` and `nohup`, and
  a backslash (`\opencode2`) all get past it. The patterns are a guard, and the sandbox is the
  boundary, and the service that a stray `opencode2 api` would start dies with the step.
- **A profile that needs no stored login has a private data home.** The run and its export use
  `<step dir>/opencode2-data`, the hello uses a directory of its own, and the sandbox binds neither
  `~/.local/share/opencode` nor `~/.config/opencode`, and no other OpenCode login path outside the cache home. What is
  private is the data home (with the session database) and the config home. What is not: the cache home
  (`~/.cache/opencode`) holds OpenCode's models cache, plugin store and downloaded binaries; it stays shared read-write
  for v1 and v2 alike; a per-unit cache is a follow-up. `uv` still finds its managed
  Pythons and tools, because L4 sets `UV_PYTHON_INSTALL_DIR` and `UV_TOOL_DIR` for the step. A tool other than `uv`
  that keeps its data under `XDG_DATA_HOME` sees an empty data home in such a step: a version manager (mise, fnm, pipx)
  bound through `sandbox.tool_paths` is one, and with `sandbox: none` every such tool in the agent's tree is.
- **A v2 profile serves the delegate** (`roles.delegate`, read-only). Its configuration is the one a live probe of 2.2.6
  ran: `read`, `glob` and `grep` allowed (the `*.env` and `*.env.*` denials of `read` after the allow), nothing else, `lsp` off and
  at most 25 steps, the same for a free model. OpenCode's `read` denials do not stop `grep` or `glob`, which match the search
  pattern, so the delegate's checkout of a v2 profile also has every `*.env` and `*.env.*` file removed (the git tree the claims
  resolve against keeps them). A run that calls a tool other than `read`, `glob` or `grep` (a `skill` call too) gives no answer and
  is asked again. Not recorded yet: a v1 delegate's `grep` also reads `.env` files (its checkout is not masked for them), and the
  owner's free models on v2 read-only.

**Refused at load.** Each message names the option and never repeats your value.

| Message | Fix |
|---|---|
| `options.provider is not supported with cli_major: 2 until the {file:} key form is recorded live (L4-OCV-013, provider_refused)` | A custom provider needs OpenCode 1. Use a built-in provider on the v2 profile. |
| `OpenCode v2 renamed provider azure-cognitive-services to azure: use azure/<model>` (and `google-vertex-anthropic` to `google-vertex`) | Write the new provider id in `model`. |
| `options.tools: list has no OpenCode v2 permission action (glob and read cover it)` | Remove `list` from `options.tools`. |
| `options.steps applies to cli_major: 2 only (v1 runs without a step bound)` | Remove `options.steps` or set `cli_major: 2`. |
| `options.cli_major: must be the integer 1 or 2` | Write `1` or `2`, not `true`, `2.0` or text. |

At the probe, a v2 profile whose `opencode2` is OpenCode 1 (or missing) fails the `binary` step with `opencode2 1.18.34
is OpenCode v1; this profile runs v2 (options.cli_major: 2, @opencode/cli 2.x): install @opencode/cli@2.2.6 (l4 doctor
--fix installs it user-locally) or remove options.cli_major`. Run `l4 doctor --fix`, then `l4 probe <profile> --role
<role> --no-cache`.

**Step bounds.** `agents.build.steps` stops a model that never ends. A judge, clarifier, reviewer and the hello get 3
(`options.steps.judge`, 2 to 20); an implementer step gets 200 (`options.steps.implement`, 10 to 2000). 200 is about ten
times the largest step count seen, in small test repositories: raise it for a large task, because the wall-clock
timeout stays the first limit.

**What you may see in a note**

| Note | What it means | What to do |
|---|---|---|
| `step_bound: opencode2 stopped at agents.build.steps 200` | The run took as many steps as its bound and recorded no denied call. A run at its bound is never `ok`, whatever it wrote. With a denied call the status is `permission_blocked` instead. | Open the raw events in the run artifact. If the work was real, raise `options.steps.implement` (or `.judge`). If the model looped, change the task or the model. |
| `opencode2 session export failed (<why>) and the stream has no final stop` | The run ended with exit code 0 and no error, but the harness could not read `opencode2 session export` (`<why>`: `no session id`, `an unsafe session id`, `exit <n>`, `timeout`, `larger than <n> bytes`, `not JSON`, or `the export has no info.outcome`) and the stream has no final `step_finish`. Without the export the harness cannot tell a finished run from a stopped one, so it does not trust it. | Retry the unit. If it repeats, as the runner user run `opencode2 session export --standalone <session id>` and look at the `<stem>.export.json` and `<stem>.export.stderr` files beside the raw events. Report the `<why>`. |
| `opencode2 session outcome <value>` | The export reports an outcome other than `succeeded`. `succeeded` and `failed` have been seen (`failed` follows an `error` event, a free model with no route), so any other value is not `ok`. | Report the value and keep the raw events: it is the first recording of that outcome. |
| `opencode2 reported an error (<type>, status <n>)`, ending `, retryable` from a status of 500 or more, or from server-side words with no status | A v2 `error` event of a kind the harness does not map to a limit or a login failure. | Retry: a judge, verifier-agent or clarifier call is retried by the run itself (3 tries, 20 s then 60 s). Status 401 or 403 is `auth` instead, status 402 or 429 (also a `[429]` in the message) a limit. |
| `opencode2 reported an error (provider.no-route), retryable` | A free `opencode/` model has no route at the moment (the server answers with `Model unavailable`, no status). The run is retried like any transient error. | Wait: the route of a free model can come back. Or use another model on the profile. |
| `auth` on an `opencode/` free model, with a 403 about the network | The free tier refused the runner's network address. This is not the key, and it hits every free profile on that runner, whatever the major. | Use a paid `opencode-go/` profile on that runner, or another runner. The profile is probed again after `availability.auth_failure_ttl`. |

**Known fallbacks.** A row marked [V] was recorded by the live check on 2.2.6, and its fixture is under
`tests/fixtures/recorded/opencode/2.2.6/`. A row marked [U] has not been recorded: it keeps a fallback that the code and
a unit test pin by name, and a later run replaces it only where it records the real behaviour.

| # | Fact | Status on 2.2.6 | Fallback |
|---|---|---|---|
| U1 | The shape of a 402 and a 429, and where `retry-after` lives. | [U] | `status_only`: 429 is `rate_limited` with the default cool-down and no reset, 402 is `quota` (credits); the body is never read for a reset. |
| U2 | Whether a v2 deny drops a tool's schema from the request. | [V] it does (`live-tools-permission`) | `tools_by_permission`: `options.tools` becomes a deny-all plus allows; a free judge keeps `ask` for `read` and `shell`. |
| U3 | The custom provider's `{file:}` key form. | [U] | `provider_refused`: `options.provider` is a load error on v2. |
| U4 | The text of an OAuth refresh failure. | [U] | `auth_by_status`: status 401 or 403, type `provider.auth`, or OpenCode 1's wording is `auth`. |
| U5 | How often the final `step_finish` is missing. | [V] 1 of 23 finished runs, one the agent's shell disturbed (`live-cli-disturbed`) | `export_decides`: the exported outcome decides; the final `step_finish` counts only when the export cannot be read. |
| U6 | Whether repository guidance (`AGENTS.md`, skills) reaches a real prompt. | [U]: `skill` is offered, and one call loaded nothing [V once] | `deny_skill_and_mask`: all disable switches, a `skill` rule, the empty judge directory and the sandbox masks. |
| U7 | Exported outcomes other than `succeeded`, and the outcome of a bounded run. | [V] a bounded run says `succeeded` (`live-bounded`), and `failed` follows an `error` event (`live-error-no-route`); [U] any other value | `not_ok_named`: any other outcome is not `ok` and is named; a bounded run is never `ok`, whatever the export says. |
| U8 | OpenCode 1 and 2 sharing one `opencode.db` over time. | [U] for a profile with a stored login; none for a profile with a private data home | `live_coexistence`: no code. Use a runner user that no v1 profile shares. |
| U9 | The cause of a leaked `…</think>` in a reply, and whether `steps: 1` makes step 1 the summary. | [V] in part: no leak in 24 runs, and `steps: 2` made step 2 the summary (`live-bounded`); [U] the cause and `steps: 1` | `strip_leading_think` (text through a leading `</think>` is dropped) and a judge bound of at least 2. |
| U10 | The exit code after SIGINT. | [U] | `harness_interrupt`: the harness's own interrupt flag decides `cancelled`. |
| U11 | How a multi-step run's export lays out its messages. | [V] one assistant message per finished step, summing to `info.tokens` (`live-implement`, `live-cli-disturbed`) | `sum_messages`: usage is the sum over the assistant messages. |

### 10.10 The output limit of an OpenCode profile

An opencode profile can say how many tokens its model may write in one reply. Use it when a judge, a reviewer or a
clarifier on that profile ends with the finish reason `length` (the ledger shows `last reason: length`) and the model
can write more.

```yaml
profiles:
  judge-oc: {adapter: opencode, auth: api_key, model: opencode-go/glm-5.3-flash, vendor: zhipu,
             options: {max_output_tokens: 65536}}   # use the model's own maximum output, not a larger number
```

- **The key.** `options.max_output_tokens` is a whole number from 1024 to 256000. It applies to every request of the
  profile: each role, each mode and the hello. A profile without the key runs as before.
- **What each major asks for.** OpenCode 1 asks for the smaller of the key and the output limit that its catalog knows
  for the model. When the catalog does not know the model, it asks for the key. Without the key it asks for at most
  32000. So on OpenCode 1 the key is a ceiling: it cannot lift a request above the limit that the catalog knows.
  OpenCode 2 asks for the key, at most 256000 and fitted to the context. Without the key it asks for the limit that
  its catalog knows, or 32000 when the catalog does not know the model. So on OpenCode 2 the key replaces the
  catalog's limit: it can raise a request and lower it.
- **How the key reaches the CLI.** On OpenCode 1 the harness sets `OPENCODE_EXPERIMENTAL_OUTPUT_TOKEN_MAX` for the run
  and the hello. The harness sets it from the profile only: a value in your own environment never reaches the CLI. On
  OpenCode 2 the harness writes `providers.<provider>.models.<model>.limit.output` into the configuration of the run,
  its export and the hello. The `auth` step makes no model call and gets neither.
- **The hello asks with the same limit.** A provider that refuses the value fails the hello. The profile is then
  unavailable, and the chain goes to the next profile before a long reply is lost. The probe shows the HTTP 400.
- **A custom provider on OpenCode 1.** OpenCode 1 asks for at most 32000 whatever the model entry of
  `options.provider` says. A model entry with `output` above 32000 takes effect only when you also set the key to a
  value up to that `output`.

Load errors. They never print the value that you wrote.

| Message | Fix |
|---|---|
| `options.max_output_tokens: must be a whole number from 1024 to 256000` | Write an integer in that range. A string, a decimal and `true` are refused. |
| `options.max_output_tokens is above the output of the model's entry in options.provider.models (OpenCode asks for the smaller): raise the entry's output or lower the key` | Make the key equal to or lower than the `output` of the model entry, or raise that `output`. |
| `options.max_output_tokens must be below the context of the model's entry in options.provider.models (the prompt and the reply share the window)` | Lower the key, or raise the entry's `context` when the model's window is larger. |
| `options.max_output_tokens must be below context_window (the prompt and the reply share the window)` | Lower the key, or raise `context_window` when the model's window is larger. |

Notes in the failure line of a run. The reason of a hello carries only the last one, the HTTP 400 note:

| Text | Meaning |
|---|---|
| `; the reply stopped at its output limit: OpenCode 1 asks for at most 32000 output tokens unless options.max_output_tokens is set (up to the model's own maximum)` (OpenCode 2: `OpenCode 2 asks for the model's known output limit, else 32000 tokens, unless ...`) | The reply stopped with `length` and the profile has no key. If the stop came well below 32000 tokens, the model's own limit is the cause and the key cannot help. Otherwise set the key. |
| `; the reply stopped at its output limit (options.max_output_tokens <n>, or less when the model or the context allows less)` | The profile has the key and the reply still stopped. The model, the catalog or the context allows less than the key, or the reply is longer than the key. Raise the key up to the model's maximum, or use a judge with a larger limit. |
| `; options.max_output_tokens is set: a provider refuses a maximum output above the model's own (HTTP 400)` | The profile has the key and the provider answered HTTP 400. The key may be above the model's maximum. Lower it. A custom provider's `grammar binding failed` has another cause and gets no such text. |

Risks:
- A value above the model's maximum can get an HTTP 400 on OpenCode 2 for every model, and on OpenCode 1 for a model
  that the catalog does not know. The hello shows it.
- OpenRouter reserves credits for the whole maximum output. A raised key on a key with few credits can turn a call
  into a 402, which L4 reads as out of credits, and the profile cools down. A recorded line reads `You requested up to
  32000 tokens, but can only afford 7377`.
- On OpenCode 1, for a model that has no input limit in the catalog, a raised key lowers the size at which OpenCode
  compacts an implementer's session by the amount of the raise. Keep the key of an implementer profile well below its
  `context_window`, or set the key on the judge profile only.
- A larger limit lets a model that loops or explains too much spend more tokens for each call.
- OpenCode 1 names the variable `EXPERIMENTAL`, and a later 1.x can drop it. The pin is fixed, and a move of the pin
  re-reads the variable.
- That an OpenCode 2 configuration for a built-in provider reaches the request is read from the loader's code. It is
  [I] until a live run records it. The block is not limit-only [I, from the 2.2.6 binary's strings, not seen in a
  request]: a provider named in it is enabled, an enabled provider counts as available without a connection (the
  request's auth can then be swapped when there is no credential or key), and a model the catalog does not know gets
  `limit {context: 200000, output: 32000}`. A profile with a credential (a stored login, `OPENCODE_API_KEY`, the free
  tier's public key) does not take that branch.

`l4 doctor` adds a note to PRV-001 for a custom-provider profile on OpenCode 1 whose model entry has an `output` above
32000 and that has no key: `<profile> asks for at most 32000 output tokens although its model entry allows <output>
(OpenCode 1's default): set options.max_output_tokens to use it`. The note does not change the status of the check.

### 10.11 Contract files copied from another repository

Use this when a file in your repository is a copy of a file that another repository owns. `l4` tells you when the two
no longer agree. It does not change the copy.

1. Name the copy in `.l4/config.yaml`:

```yaml
contracts:
  - id: scheduler-api
    copy: fixtures/scheduler.openapi.yaml
    format: openapi            # or bytes
    source:
      remote: git@git.example.invalid:acme/scheduler.git
      ref: main
      path: api/openapi.yaml
```

2. Run `l4 contracts check`. It reads the head of the branch with your own git credentials and asks no question. For
   each contract it shows the source commit, your commit, and the new, accepted and settled differences.
3. For each new difference, decide which side is wrong. Do not copy the whole source file over the copy: the source can
   be the side that is wrong.
4. To keep the differences that stay, run `l4 contracts accept scheduler-api --reason "<why>"` in a terminal. It records
   all present differences of that contract. An agent cannot run it. Commit `.l4/contracts/scheduler-api.json`.

| Exit code | Meaning |
|---|---|
| 0 | No new difference. |
| 11 | A difference that nobody accepted. |
| 3 | A contract could not be read. This is not "no differences". |
| 2 | The configuration or an argument is wrong. |

A machine that has a clone of the source can use `--source-dir scheduler-api=<path>`. It reads `origin/<ref>` of that
clone and does not fetch, so fetch the clone first.

In `openapi` format, wording is not a difference: descriptions, summaries, examples, titles, tags, operation ids, `x-`
keys and schema names. Root `servers`, security scheme definitions and `webhooks` are not compared.

## 11. Known limits of 0.4.63

These limits make operation more difficult. Know them before you start.

- From 0.4.61, an old skipped test of a changed test file is a hold when a base report also holds it as
  skipped, the file adds or changes no skip construct that the harness reads and nothing inside the file that decides
  whether an unchanged skip skips (a flag, a guard's condition, a helper, a fixture, an import), the unit changed the
  file only in places that cannot change why a test skips (a comment, a blank line, the body of a test beyond what skips it, a plain `pytest.mark.<name>`, a whole new standard library import of an unused name), and no test-support, runner, setup or dependency file changed. Otherwise it
  stays a finding, also when the change outside those places looks unrelated (a new helper, fixture or flag in the file, a
  changed docstring, a name added to an `import` line that was there). The check sees Python test files only. The base
  report is step 1's own reference, an earlier round's record that has the statuses, or one more run of the base's test
  gate in a worktree (once for a base and a command: the round that makes it writes the statuses into its
  `integrity.base_tests`); when none can be had the finding stays and the step note says why.
  What it does not tell apart ([7.1](#71-awaiting_human-a-question-waits-for-you)): production code the unit changed, a module the file imports that the unit did not change (an added import is allowed only from the standard library), run-time or import-time state that another test sets (its body, decorator or default values), a changed sibling test module the file imports, and dynamic forms and plugins that read test names (`exec`, `getattr`, `importlib`, `globals()`, a plugin such as test dependencies). The base run and the head's gate do not have the same environment: the base
  worktree run has the network off and no `PYTEST_ADDOPTS`, while the head's gate has `gates.network` (`allow` by
  default). A skip that depends on the network can look skipped at the base only, so the base report holds as skipped a
  test that would run, or fail, at the head. Your accept says the tests ran or pass where they can run. Three more
  limits: (1) the rule that only a person answers the hold relies on the actor detection of L4-QMD-009: an agent that
  edits `questions.md` by hand without `l4 questions` is read as a person; (2) the close of a fix unit by `l4 retry`
  writes `question.superseded` before the commit of the task it releases, so that the event travels inside that commit,
  and the `task.done` after it (it names the commit's sha). A run that ends between the two leaves a commit with no
  `task.done` event, which step 1 does not count as a missing red or green, and the question's Status and the ledger
  agree. If the closing commit itself fails, the ledger says `question.superseded` while `questions.md` still says open
  and the task is unticked, until the next run: the request to close is still pending, so that run closes the fix unit
  from the start and writes the event again (the same ids, harmless). Between the two runs `l4 status` and the plan read
  the ledger and can show the question as closed although `questions.md` says open: read the file, or run again; (3) a
  reject of the hold can escalate with `same_failure` or `fix_rounds_exhausted` when those are decided first
  ([7.3.4](#734-escalated-with-skipped_tests_rejected)). A unit that is already in `fixing` for the old finding needs
  the pin upgraded first and then `l4 retry`; a retry on the old harness spends a fix round.

- With `gates.test.red_check: targeted`, a new test file that breaks an old test only when they run together shows at
  green and not at red (also after a resume), and green cannot change the frozen file. The harness names the cause and
  runs the later red steps of the unit whole, but it has no path that redoes a red commit: `l4 restart` is the way out.
- One full L4 unit has run on OpenCode 2, in a container ([10.9](#109-opencode-v2)), and the adapter was checked live
  through its probe and run. Watch the `verification.md` of the first unit on a `cli_major: 2` profile in your repository.
- Only the run that stopped a unit has the cause in its log. Later CI runs do not mention it. Read the `REASON` column
  of `l4 status`, or `l4 status --unit <unit>`.
- A unit that stopped before harness 0.3.0 has no recorded `detail`. Its `REASON` shows the old text, its
  `halt_reason` can be empty, and its note can say "no fix round is left" also when rounds are left.
- After a refused operator label, the heading of the note shows the short code of the cause, not the text.
- The harness writes tracebacks only with `-v` after the command name. The CI templates do not use `-v`.
- Local commands find the project from `origin` when `origin` is on github.com (GitHub) or on a GitLab host. For
  another origin, set `GITHUB_REPOSITORY` (GitHub) or `forge.gitlab.api_url` and `forge.gitlab.project` (GitLab).
  Without them, the commands that need the project stop with exit 2.
- The harness reads the labels `l4:retry` and `l4:resume` only on an open PR of a unit in `halted`, `escalated` or `waiting_capacity`.
  For a unit in `in_review` or `merged`, use the command. The label `l4:restart` is also read on the closed PR of an
  `abandoned` unit.
- A corrupt `ledger-pending/` on the lock ref has no procedure ([7.9](#79-corrupt-ledger)).
- `l4 retry` and `l4 resume` do not check membership, although the help of `l4 resume` says "members only".
- `l4 resume` starts no run and does not look for a spec edit. `l4 retry` starts one and takes a spec edit that a person
  pushed before: it sends the unit to `implementing` ([7.14](#714-change-the-spec-of-a-unit-that-has-a-branch)).
- From 0.4.45, `l4 status`, `l4 plan`, `l4 resume`, `l4 run` and `l4 archive` fetch the unit, lock and plan refs on your
  computer too. A fetch needs the network and a credential: offline, `l4 status` shows the local refs after one warning
  (it waits 15 seconds at most), the others stop with exit 1 (exit 3 for a refused credential). `--no-fetch` reads the
  local refs but does not reach the worktree of `l4 run`, `l4 resume` and `l4 archive`, which fetches the unit and the
  base branch. That worktree builds its fetch credential without the URL of `origin`, so with `forge.type: auto`, a
  github.com `origin` and the token variable set it names GitLab's user name for the token. This is read from the code; it is not verified that a fetch fails because of it.
- A spec push during `fixing` or `waiting_capacity`, and one that `l4 verify` finds, is recorded and waits until the fix unit
  ends, capacity is restored or the next `l4 run` ([7.14](#714-change-the-spec-of-a-unit-that-has-a-branch)).
- A unit whose own new browser test is broken (it errors before any check) cannot be repaired by a fix task from
  0.4.45: the fix chore runs the browser tests, fails its attempts, and the unit halts on `max_task_attempts` for a
  person to correct the test ([7.2](#72-halted)). Before 0.4.45 such a chore could be ticked done by a no-op or bend
  correct code to suit the test. From 0.4.59 the green step of the task that wrote a browser test runs it, so a wrong
  test is usually met there and not first at verification. That step is skipped, and verification step 3 runs the test
  as before, when the e2e command selects tests (`-m`, `-k`) or shares a directory with the unit tests, when the test
  is not in the report, and for browser tests in another language or in a support-only change.
- A lock does not protect a local run against a CI run on another computer. A local `l4 retry`, `l4 resume` or
  `l4 restart` while CI works on the same unit can fail with exit 1.
- Without the forge credentials, `l4 status` in GitHub Actions stops with `internal error: GitError` instead of a
  clear message.
- A retry note exists only for a unit halted on `max_task_attempts`. A stop with another cause, a label, a spec push and
  `l4 restart` give no note.
- `max_cost_usd_per_unit` is still not enforced. The `limits.max_cost_usd` of a plan is checked between unit runs only,
  so one run can pass it, and an escalation to a dearer profile can raise the cost of that run.
- `implementer.result_repair_attempts` is in the config, and no code reads it. A step with no result object fails its
  attempt with no repair call.
- `budgets.max_iterations_per_unit`, `budgets.max_cost_usd_per_unit`, `budgets.no_progress_iterations` and
  `budgets.same_error_repeats` are in the config, but no breaker uses them.
- `l4 questions accept` and `answer` do not write ledger events. The next run records `question.answered`. An agent
  caller follows the agent rule of [7.1](#71-awaiting_human-a-question-waits-for-you). To see the change before
  the push, use `--no-push`.
- The commands and options of [10.4](#104-commands-for-operation) that are not available.
- An OpenCode step or a `command` step with one silent command longer than `implementer.idle_timeout` is stopped. The
  stream of OpenCode shows a tool call only at its end, so L4 cannot see that the call is open. From 0.4.58, the idle
  limit of such a step is raised to at least 1.5 times the longest gate run of the unit run plus 60 seconds, so the
  test, lint and typecheck gates need no change of `implementer.idle_timeout`; raise it only when a step is idle for
  another reason (a long command that is not a gate, or a gate not yet run in this unit run). A claude-code, codex or kiro-cli step is not stopped while a tool call
  is open. From 0.4.42, with a later profile in `roles.implementer`, an OpenCode step whose first tool call runs longer
  than `implementer.idle_timeout` reads as silent: the profile cools for `availability.default_cooldown` and the task
  moves on, at most once per task, and the second such stop of the task counts as a failed attempt (the limit is then
  the raised one).
- `Last activity:` of `l4 status` can be one step old: it comes from the ledger on the unit branch, and the ledger is
  pushed at each step commit. A cancelled run shows as an open run until a later run starts; `l4 yolo status` calls
  it "ended without a record" once it is older than its job timeout or its CI run completed (L4-IMP-073).
- With `bwrap`, a gate and an agent start from an **empty home** and an empty runner cache (0.4.18). The harness puts
  back, read-only, the tools it finds: the `PATH` entries and the install roots of their symlinks, `$L4_HOME`, uv's
  Python and tool directories, the corepack home and `~/.serena`. A tool under the home that it does not find fails inside
  the sandbox with "command not found" or a broken virtual environment. Add its directory to `sandbox.tool_paths` (both
  sandbox kinds, read-only). An entry that is, holds or lies inside a login is refused when the configuration is loaded.
  `l4 doctor` row SANDBOX-003 proves on the runner that a file in the home, in another unit's step directory and in the
  lock directory is not readable. With `sandbox.mode: none` (accepted risk) none of this applies.
- A `gates.setup` command that needs a private registry login (`~/.npmrc`, `~/.config/pip/pip.conf`, `~/.netrc`) gets
  it only through `sandbox.setup_paths`, read-only, in the sandbox of the setup command and nowhere else. Setup runs
  code the agent can influence (a build hook, a `postinstall` script), so that login is in its reach: use a token that can
  only read packages. Doctor row SANDBOX-004 warns as long as the key is set.
- Go projects: `GOMODCACHE` and Go's checksum database cache (`GOPATH/pkg/sumdb`) are read-only in every gate but
  `gates.setup`, so a Go command there that must fetch or verify a module fails (`open .../pkg/sumdb/...: no such file or
  directory`). Run `go mod download all && go mod verify` in `gates.setup`. A tool with a cache of its own
  (golangci-lint: `GOLANGCI_LINT_CACHE`; anything under `~/.cache`) must point it at `.l4-out/` in the gate script. Doctor
  row SANDBOX-005 warns when a Go project's `gates.setup` has no `go mod download`.
- `.venv` and every `node_modules` are read-only in every gate but `gates.setup`, and `node_modules/.cache` and
  `node_modules/.vite` start empty at every gate. A test gate that writes elsewhere in `node_modules` (a code generator
  such as `prisma generate`) fails with a read-only error: move that command to `gates.setup`.
- After every agent step and every other gate, the harness compares `.venv` and `node_modules` with what the last
  successful `gates.setup` built. A directory that differs is **removed** and the next `gates.setup` builds it again, with
  the ledger events `env.rebuilt` (what differed, and why) and, for a file nothing explains, `guard.violation` with
  rule `environment`. A dependency change that goes through the manifest and the lock file (`uv add`, `npm install`) is
  expected and costs only the rebuild. An upgrade whose manifest changed but whose lock file did not is a `guard.notice`
  (not a failure). A Python startup hook (`*.pth`, `sitecustomize.py`) that no installed package lists is always a
  violation. The verifier's workbench builds its own environment: its first `gates.setup` removes the implementer's.
- The package caches (`uv`, `pip`, `npm`, `pnpm`, `go`, `gobuild`) are read-only in every sandbox but a `gates.setup`
  command's, and each agent step and gate works in a private scratch cache that is emptied: `uv add` or `npm install`
  in a step downloads again, and a test gate with `gates.network: none` that needs a package setup did not download fails
  (Go's module cache is read where it is). The verifier builds from its own cache, emptied at the start of each round, so a
  verification costs one download (or the seed copy). Put every download in `gates.setup`.
- A project with **no `gates.setup`** gets no baseline: every `.venv` or `node_modules` that a step or a gate leaves is
  removed, so a test command that builds its own environment (`uv run`) builds it in every gate. Set `gates.setup`.
- Per-unit directories under `$L4_CACHE` carry the repository key (0.4.18): `units/<key>/<fw>/<name>`,
  `pending-unpublished/<key>/<fw>/<name>`. A cache starts empty once after the upgrade, and the old
  `units/<fw>/<name>` directories can be deleted by hand; the harness never touches them. A run file of the earlier
  `pending-unpublished/<fw>/<name>` layout is published by the repository it records (its key, or the project path of its
  CI link); any other, a run you made locally included, stays and a warning names its directory and the count: move
  such a file into the keyed directory by hand to have it published.
- The delegate's read-only mode: Codex's `-s read-only` runs inside the sandbox like the implementer's mode and is
  expected to work. Claude Code's `--permission-mode plan` with a structured result in stream-json mode was checked
  live in normal mode on 2026-10-19 (`docs/live/delegate-answers/2026-10-19.md`): a delegate on `claude-opus-5-5`
  answered a question from a project document and the next run was chained, escalated one with `l4:needs-person`, and
  accepted two verdict questions after reading the files. Verified for normal mode (`delegate.scope: all`); [U] in plan
  mode (an agent cannot activate a plan), and the idle runs were only partly checked. If a delegate step fails for
  that reason, the question is deferred and then escalated; set `delegate.enabled: false` until the cause is fixed. The
  delegate's `Read`, `Grep` and `Glob` see the unit head in a detached worktree, not the work tree of any person, and
  it cannot run a test: a claim of the form `test:<id>` is checked against the last test report of the unit only.
- The `opencode` and `kiro-cli` delegates were checked live on 2026-10-21 (`docs/live/delegate-answers/0.4.22.md`):
  `opencode` 1.18.34 and `kiro-cli` 2.32.0 answered technical questions, `kiro-cli` also verdict questions, with only
  their read tools; a tooled `kiro-cli` agent runs with `--v2`, a pinned model and the prompt on standard input.
  Before an `opencode` delegate runs, the harness removes the instruction files (`AGENTS.md`, `CONTEXT.md`,
  `CLAUDE.md`) from the detached checkout that it reads, so a nested file cannot steer it: a nested `AGENTS.md` in the
  unit was absent from what the delegate saw and did not steer its answer. Still [U]: whether either CLI writes into
  its working directory (`.opencode/`, `.kiro/`; the worktree is bound read-only, so such a write would fail without a
  trace), what the `kiro-cli` read tool can reach outside the worktree (the agent's `toolsSettings` is empty), and
  which model id the `kiro-cli` session file names for a pinned model (no mismatch was reported). The sandbox's
  read-only bind and empty home are the bound. A profile's `options.tools` is ignored in this mode. Under
  `independence: model`, a `kiro-cli` profile on `model: auto` vetoes every delegate (7.1).
- A delegate profile whose `hello` probe fails escalates the question at once, also when the hello only timed out
  (a free OpenCode Zen endpoint can be slow), and an escalation is final for that question: the delegate does not ask
  it again. Answer it yourself (7.1). Keep a free model last in `roles.delegate`, after a profile that can serve.
- `l4 doctor` row DLG-001 checks, for each kind in `delegate.kinds`, that one profile of `roles.delegate` may answer
  it and is independent of every asker of it (the judges and the implementers for a verdict question, the
  implementers for the others). A chain whose only profile that is independent of them is a free-tier model (which may
  not answer verdicts) fails it, naming the kind. Before 0.4.22 it passed, and every verdict question escalated with
  `no independent delegate`. Put a profile on another model than the judges and the implementers that may answer
  verdicts in `roles.delegate`, or leave `verdict` out of `delegate.kinds`.
- The login lock files (`~/.cache/l4/locks`) and the unit lock files (`$L4_CACHE/locks`) are not readable inside the
  sandboxes while they lie under the home or the runner cache. A `$L4_LOCK_DIR` set to a path outside both stays visible.
- The run log can say that the artefacts are uploaded when the rendered workflow has no upload step. Check the
  workflow for `actions/upload-artifact` before you look for the gate logs in the run.
- A change to a gate script on the base branch does not reach a running unit. The unit runs the gate script of its own
  branch until a person merges the base into the unit branch (`git merge origin/<base>`, push, then `l4 retry`).
- XCTest results that `swift test --xunit-output` writes have `message="failure"` only, for an assertion and for a
  thrown error. Red cannot tell them apart, so a new XCTest test that fails has no failure kind and red does not accept
  it. Use a reporter that writes the assertion message. Swift Testing, JUnit 5, JUnit 4 and Truth reports are read
  (`Expectation failed:`, `AssertionFailedError`, `ComparisonFailure`).
- In a project with code in more than one language, the zero-value run and the base run vary Python files only. A test in
  a language that L4 does not vary (TypeScript, Go, Java and others) is held, not checked: the check cannot make it
  fail, so it is inconclusive and the chore waits for a harness question (`accept` replays it, `retry` runs the check
  again). A person decides whether the test looks at the answer. Step 4 of the verifier takes Python test files only, so
  such a test keeps its `no proof` finding.

## 12. Delivery plans

A delivery plan orders units. It also sets limits for a group of units. A person activates the plan once. The harness
then runs the units one at a time, in the order of their dependencies. [yolo-mode.md](yolo-mode.md) describes the plan
file and the safety rules. This section tells you how to operate a plan.

> **CAUTION:** Sections 1 to 11 apply to a plan with `merge: human`. With `merge: auto`, the harness merges the PR of
> a unit that is in a plan. The harness never merges a unit that is not in an active plan with `merge: auto`.

> **NOTE:** GitLab is not validated live for plans. The plan logic uses only git and calls that exist on GitHub and on
> GitLab.

### 12.1 The states of a plan

The state of a plan is in the ledger of the plan: the ref `refs/l4/plans/<plan-id>` on `origin`. A person does not
edit this ref. Use `l4 yolo status <plan-id>` to read the state.

| State | What it means | Who acts next | Command |
|---|---|---|---|
| `new` | The plan file is on `<base>`. The harness did not examine it. | Harness | `l4 yolo check <plan-id>` |
| `refused` | The checks found an error in the plan. | **Person** | `l4 yolo check <plan-id>` |
| `admitted` | The checks passed. The review did not run yet. | Harness | `l4 yolo review <plan-id>` |
| `reviewed` | The review ran. A person reads it. | **Person** | `l4 yolo activate <plan-id> --reason "<why>"` |
| `active` | The harness runs the units. | Harness | `l4 yolo status <plan-id>` |
| `waiting` | The current unit waits for a person or for capacity. The harness continues by itself when the cause is gone. | **Person**, or harness | 12.4 |
| `stopped` | A fault stopped the plan. The harness does nothing until a person acts. | **Person** | 12.3 |
| `cancelled` | A person cancelled the plan. This state is final. | None | `l4 yolo report <plan-id>` |
| `completed` | Each unit is integrated. The report is ready. | **Person** | `l4 yolo report <plan-id>` |

```mermaid
stateDiagram-v2
  [*] --> new
  new --> refused: checks find an error
  new --> admitted: checks pass
  refused --> admitted: plan file corrected, checks pass
  admitted --> reviewed: review in CI
  reviewed --> active: l4 yolo activate
  active --> waiting: question, capacity
  waiting --> active: the cause is gone (the harness continues), or l4 yolo resume
  waiting --> stopped: fault
  active --> stopped: fault
  stopped --> active: l4 yolo resume
  active --> cancelled: l4 yolo cancel
  waiting --> cancelled: l4 yolo cancel
  stopped --> cancelled: l4 yolo cancel
  active --> completed: all units integrated
```

### 12.2 Procedure: review and activate a plan

Or simply: `l4 yolo go <plan-id> --reason "<why>"`. It runs the steps below from a committed plan (push, check, review,
findings, accept and activate), goes on from where the plan is, and stops with one `Next:` command. A person's run
activates the plan; an agent's run stops at a person's step (exit 27, or exit 28 with the person's cancel command when
another plan holds the target; an agent never runs a person's command, `next_by: person` in `--json`). A person's run
asks to type the plan id before it activates (`--yes` skips that). Its exit codes:

| Exit | Stop | Do |
|---|---|---|
| 0 | active (now, or already) | `l4 yolo status <plan-id>` |
| 20 | preflight: a dirty tree, an uncommitted plan file | the printed fix, then run it again |
| 21 | push: diverged, another branch, `--no-push`, refused | the printed command |
| 22 | not admitted | `l4 yolo check <plan-id> --worktree`, step 3 below |
| 23 | the plan is cancelled or stopped | `l4 yolo status <plan-id>`, 12.3 |
| 24 | no review within `--wait`, or CI could not be asked | run `next_command` (the go command itself when the review has only not arrived yet; the command that starts a run when CI could not be asked), then `l4 yolo go` again |
| 25 | `--local`: the judge cannot run | run it without `--local` |
| 26 | a subject is not `READY` | [12.2a](#122a-procedure-the-review-is-not-ready) |
| 27 | a person's step | a person runs the printed command |
| 28 | a command refused | the printed fix |
| 29 | the plan id was not typed | run it again |

The steps one by one:

1. Put the plan file in `.l4/plans/<plan-id>.json` on `<base>`. Push it. To make the file, use 12.8.
2. Run `l4 yolo check <plan-id>`. It prints the findings and the order of the units. It changes nothing. Before the push, run `l4 yolo check <plan-id> --worktree`: it reads the plan files and the units from the working tree.
3. If the exit code is 2, correct each finding. Push the plan file again. Do step 2 again.
4. Run `l4 yolo review <plan-id>`. This starts a run on `<base>`. The run reviews the plan.
5. Run `l4 yolo status <plan-id>`. Read the verdict of each unit and each batch.
6. If a verdict is not `READY`, follow [12.2a](#122a-procedure-the-review-is-not-ready). Then do steps 4 and 5 again.
7. Run `l4 yolo activate <plan-id> --reason "<why>"`.

> **WARNING:** `l4 yolo activate` freezes the spec of each unit and the plan file. If a person changes a frozen spec
> afterward, the plan stops with `inputs_changed`. The same is true if a person edits the plan file of an active plan.
> A later review or admission of the file does not change what the activation froze.

The review asks the profiles of `roles.plan_judges`, and those of `roles.judges` when `plan_judges` is empty or not
set. A `plan_judges` list replaces `judges` for the plan review only: unit verification always uses `roles.judges`, and
the two lists are never joined. The review goes to the next judge of its chain when a judge cannot answer a subject (a
unit, a batch, or a part of a batch):
- A judge that is not usable (a failed probe, a cool-down, no sandbox) is skipped and named.
- An error discards the judge for the rest of the review.
- A reply that stopped at the output limit, or that breaks the schema twice, discards the judge for that subject only.
- A usage limit cools the profile down.
- A timeout ends the review for this run: the next judge is not asked in the same job.

Each answer is kept. A review that finishes is recorded once as `plan.reviewed`, which names the judge of each entry
(`judge`) and, for the review, `judges` and `failures`. The log and `l4 yolo review --local` and `--worktree` print one
line per failure: `<profile>: <subject>: <kind>: <detail>`. With one judge, a reply that breaks the schema twice is
still BLOCKED.

To give the review its own judge, set `roles.plan_judges`; do not cut `roles.judges` to one judge for a review. A chain
of one judge has no fallback: when that judge fails, a unit's verification can wait for capacity (`waiting_capacity`),
and a review whose chain has one judge ends incomplete. `l4 doctor` (CFG-013) warns when `roles.judges` or
`roles.plan_judges` has one profile.

If a call has no answer, the review is incomplete and does not record `plan.reviewed`. It records
`plan.review_incomplete` instead: the subjects answered, the subjects left, each judge and its failure, and the cost,
which is charged to the plan. The plan's status, review and activation do not change. The next run reuses those answers
and asks only the rest, and it asks a judge that failed a subject after the other judges. The log says
`the review is incomplete (<reason>): <a> answered and kept, <l> left`, and while the review is not current
`l4 yolo status` shows `incomplete`, the failures and a `fix:` line under `review:`. The reason and its fix:
- `no_judge`: no judge was left for a subject. Fix the profiles named in the failures, run `l4 doctor --live`, or set
  `roles.plan_judges`.
- `timeout`: a judge did not answer within `yolo.review.timeout`. Raise it, or put another judge first in
  `roles.plan_judges`.
- `job_time`: the CI job had less time left before its soft deadline than `yolo.review.timeout`. Give the job more time
  or lower the timeout. `l4 doctor` (CFG-012) warns when the timeout does not fit `ci.time_budget`.

`l4 yolo review --local` and `--worktree --record` record the same event and exit 12 with the same lines; a `--worktree`
dry run keeps the answers in its local cache and exits 12. A judge failure that reaches the command any other way
records nothing, and the next run tries again.

The review's keys, set on the base branch: `yolo.review.timeout` (`15m`, at least `1m`) bounds each judge call, and
`yolo.review.max_batch_chars` (default `0`: no size split) is, when positive, the length of a batch's material above
which the batch is reviewed in parts. With the default a batch is asked whole, and is reviewed in parts when its whole
call stops at the output limit or times out, and when a part of it was answered in an incomplete review since the
latest review that finished (a part that only a finished review recorded is reused when the batch is split, but does
not split it: once a review has finished, a changed batch is asked whole again, in a `--worktree` dry run too;
`--fresh batch:<id>` asks a batch again). A part shows one unit in full with the other units cut at 6,000
characters each, and one part shows every unit at that depth. The parts' verdicts make the batch's verdict, and its
`missing` says `judged in <n> parts` and why, with `no call saw two units of the batch in full together`, and the
verdict carries one minor finding that says so (`this batch was reviewed in parts: no judge saw two units' full text
together, so defects visible only across units may be missed`). It blocks nothing, also when a person accepts the
batch: it is not carried into the accepted findings of a unit, so no verifier answers it and no `merge: auto` unit
waits for it. `l4 yolo findings` shows it, even for a READY batch (it is not counted among the minor findings), and
`l4 yolo status` lists the batches judged in parts. A batch split after an opencode judge stopped at its output
limit can often be judged whole with `options.max_output_tokens` on that judge's profile
([10.10](#1010-the-output-limit-of-an-opencode-profile)). Read the interfaces the batch's units share
together yourself. If the size
limits cut some of the unit's own material, the verdict is at most `NEEDS_REVISION`, and the finding names the file, its
size, the budget and the key to raise. The limits are `yolo.review.max_file_chars` (20,000), `max_folder_chars` (80,000)
and `max_dependency_chars` (20,000). A cut of a prerequisite folder does not block.

The activation is refused with exit 2 and the cause in these cases:
- The review is stale: `activate: the review of <plan-id> is stale against origin/<base> (<sha>):`, then one line for
  each cause (the plan file's two digests; each unit whose spec digest changed, with where it is read and the files that
  changed; a subject the review did not judge; unpushed commits as a `local:` line) and a `Fix:` line with the exact
  command. `l4 yolo status` shows the same lines under `review: stale`. A `local:` line means the change is in your
  commits and not on `origin`: push, then `l4 yolo review <plan-id>`.
- The review was made with an older review prompt (the first line names both versions;
  `l4 yolo status` shows `review: stale (the review prompt changed)`).
  Run `l4 yolo review <plan-id>`. After a harness upgrade, CI reviews again (and the judge agent charges for it) every
  plan that is not yet activated and every plan that is stopped with `inputs_changed`. A plan that is active is not
  reviewed again, and a resume of a plan stopped for a limit needs no new review.
- A unit or a batch is not `READY` and has no acceptance that holds ([12.2a](#122a-procedure-the-review-is-not-ready)).
  The refusal names the most severe finding of each item and `l4 yolo findings <plan-id>`. An acceptance that no longer
  holds is named: `the acceptance by <by> was for other material`.
- `merge: auto` is in the plan, but `forge.merge_policy` is `human`. Set `forge.merge_policy: auto`, or set
  `merge: human` in the plan.
- The target branch is not on `origin`.
- Another plan is active on the same target.

The checks of `l4 yolo check` give these findings, among others:
- `held_by_other_plan`: a unit is also in another plan file. Remove the unit from one of the two files.
- `intake` with `forbidden_path` (0.4.40): a pending task of a unit that has not started implementing names a missing
  file that `odd.forbidden_paths` forbids. The finding names the task, the path, the glob and the fixes (see 7.8).
  Warnings for an existing file, a directory or a mention outside the tasks print as `warning: forbidden_path: …`
  after the order line, and the exit does not change. A task that delivers documentation which a test glob covers
  prints `warning: test_path: …` the same way (0.4.44, see 7.8 for the two fixes).
- `unsupported_profile`: a profile names `e2e`, but `gates.e2e.serve` is set. The harness does not start an app server
  for a plan. Remove `e2e` from the profile.
- A limit that is not valid: `max_unit_attempts` or `max_runs` below 1, `max_cost_usd` below 0, or a `deadline` with no
  time zone. Correct the limit.

If the plan file is not valid JSON, `l4 plan` and `l4 yolo status` report the file. Such a file holds no unit. If the
JSON is readable but the plan is not valid, the file still holds the units that it lists (see 12.5).

### 12.2a Procedure: the review is not `READY`

A unit or a batch is `NEEDS_REVISION` or `BLOCKED`. The review is incremental: a subject whose material was judged
before keeps its verdict at no cost, so only changed units are judged again. Material is the unit folder, its
prerequisites as shown, its plan entry and the review prompt version.

1. Run `l4 yolo findings <plan-id>`. It reads the latest review, calls no model and writes nothing. For each subject
   that is not `READY` it prints every blocking and major finding in full, with an id `F-xxxxxx`, the criterion and a
   `Resolve:` line, the count of minor findings, and what changed since the previous judgement (`new`, `repeated`,
   `gone`, `persistent` criteria). `--all` adds `READY` subjects and minor findings; `--json` is for scripts.
   When `l4 yolo accept` would refuse a subject, the text view prints `accept: not available: <why> (<fix>)` and
   the JSON subject has `"accept_refusal": {"why", "fix"}` (`null` otherwise; `accept_available` stays).
   A `BLOCKED` item with a `schema`, `unit_missing` or `completeness` finding was not reviewed: run the review again,
   or push the missing folder or remove the unit from the plan.
2. Do what each `Resolve:` line says: edit the specs of the unit, or the plan file (for example a `depends_on`).
   A `material_cut` finding names the file, its size, the budget and the key to raise (`yolo.review.max_file_chars`,
   `max_folder_chars`, `max_dependency_chars` in `.l4/config.yaml`). A prerequisite folder that is cut does not block;
   it is listed in the `missing` of the dependent unit.
3. Run `l4 yolo review <plan-id> --worktree`. It reviews the working tree, uncommitted edits included, with the same
   prompt and rules as CI. It is a dry run: it writes nothing to the plan ledger and charges nothing to the plan. It
   prints the digests, the verdicts, the findings and the cost, and exits 0 when every subject is `READY` or accepted,
   else 2. Repeat steps 1 to 3. `--fresh <subject>` (repeatable) is a dry-run tool: it judges a subject again even
   when its material is known. A dry-run verdict lives in a local cache and is never recorded as it is.
4. When every subject is `READY`: commit the plan file and the unit folders, and push them to `<base>`. The order is
   commit, push, then `--record`: run `l4 yolo review <plan-id> --worktree --record`. It fetches `origin/<base>` and records only when HEAD is that
   commit; otherwise it refuses (exit 2) before any judge call and names both short shas, the commit counts, the paths
   that differ and the command (`git push origin HEAD:<base>`, or the pull). It reuses only a review already on the
   ledger; every other subject is judged again (one judge call each, charged to the plan), and its entry records
   `source: worktree`, the judge profile and the sandbox. It records the review as `plan.reviewed`, with `target_rev`
   and `unit_revs`, and refuses (exit 2) while a path of the plan has an uncommitted change. `--record --fresh
   <subject>` is refused (exit 2) when the ledger already holds the current material of that subject: agree with it
   (`l4 yolo accept`) or change the material.
5. CI finds the review current and does not judge again. Run `l4 yolo activate <plan-id> --reason "<why>"`.

If a unit has a branch on `origin`, CI reads its folder on that branch, so `--record` refuses a unit whose branch holds
a spec digest other than HEAD's (`review: --record: CI reads <unit> on its branch <branch> (<sha>), where its spec
digest is …; HEAD has …`). A difference in check marks or harness files does not count. Change the spec on that branch
(7.14), or let CI review: `l4 yolo review <plan-id>`. `l4 yolo review <plan-id>` and `--local` print a `warning:` when
your commits are ahead of `origin/<base>` in the plan file or a unit folder: they read `origin`, so push first.

**When the judge keeps finding more.** After real attempts to fix a unit, a person may accept its remaining findings:

```sh
l4 yolo accept <plan-id> <subject> --reason "<what the implementer should do>"
```

The command prints every finding, then asks for the plan id to be typed (a person's `--yes` replaces that; the prompt goes to stderr). It records the subject's latest verdict, with
its findings, the reason, who accepted and whether a person or an agent. The reason goes to the implementer and to the
verifier ([12.2b](#122b-where-an-accepted-finding-goes)); write what to do where the spec is silent, for example
`keep the thresholds; run the timing tests with a 3x tolerance`. Then run `l4 yolo activate <plan-id> --reason "<why>"`.
The activation lists every accepted subject with who accepted it and the reason. `l4 yolo accept <plan-id> <subject>
--withdraw --reason "<why>"` removes an acceptance.

The command is refused (exit 2, with the cause and the fix) when:
- the subject is `BLOCKED`, whatever the cause;
- the subject has a blocking finding: fix the spec;
- the subject has a `material_cut` of its own folder: shorten the file or raise `yolo.review.max_file_chars`;
- the subject was judged not `READY` on fewer than `yolo.review.accept_after_rounds` versions of its text (default 2).
  A version is a different text of the subject; a verdict reused, or judged again after a change of a prerequisite or of
  the prompt, is the same version;
- the plan is active;
- the command is run by an agent (no terminal, or `CLAUDECODE`, `CLAUDE_CODE_ENTRYPOINT`, `AI_AGENT`, `CODEX_SANDBOX`
  or `L4_RESULT_PATH` is set), unless `yolo.review.accept_by_agents: true` is in `.l4/config.yaml` at `origin/<base>`.
  An agent that is allowed to accept is marked `(accepted by an agent)` in the activation output.

An acceptance holds while the latest review keeps the same material and findings. Any change of the unit folder, a
prerequisite, the plan entry or the review prompt voids it: the subject must be reviewed, and accepted again if
needed. The status and the activation refusal say why in one line (`other material`, or `other findings of the same
material`, with the accepted and the latest material and findings and when each was judged).

**When the judge cannot run.** If no judge can answer (a usage limit, a failing tool chain) there is no review to
iterate on. First ask CI: `l4 yolo review <plan-id>`. If that cannot work either, a person may accept the whole plan as
it is, with no model review:

```sh
l4 yolo accept <plan-id> --all --force --reason "<what the implementer should know>"
```

The command prints each unit and batch with what it overrides, then asks the person to type the plan id (`--yes`
replaces that). It appends `plan.admitted` (when the plan is not yet admitted) and `plan.force_accepted`, with the
digests it holds for, and calls no model. Specifications that no model reviewed get built: the implementer and the
verifier are the only checks. It is refused for an agent whatever `accept_by_agents` says, and for a plan file that is
not a plan, an active plan, an unknown unit, a cycle, an open question or a unit with no files. Then run
`l4 yolo activate <plan-id> --reason "<why>"`: the activation prints
`<subject>: force-accepted without review by <who> (<reason>)` for each subject. A change of the plan file or of a
unit's spec voids the force acceptance for that subject, and the refusal names the subjects; run the command again, or
`--withdraw` it. `l4 yolo status` and `l4 yolo findings` show it.

**macOS and other hosts without `bwrap`.** Outside CI, `--worktree` and `--local` run the judge unsandboxed when its
adapter has no tools (`claude-code`, `opencode`), and print `judge unsandboxed (bwrap was not found on PATH): it has no
tools and runs in an empty folder`. A `codex` judge is refused (exit 3): use a `claude-code` or `opencode` judge profile
for the local review, or let CI review. In CI the sandbox is required.

**Cost.** A review of the working tree judges only the subjects that changed, and a judged subject costs what a CI
review of it costs. The output ends with `cost: $x.xx (n judged, m reused)` and the plan's recorded review total against
`limits.max_cost_usd`. A dry run is not charged to the plan.

### 12.2b Where an accepted finding goes

An accepted subject carries its findings through the run. Do nothing unless the plan waits. A force-accepted unit carries
the reason and no findings: the implementer's prompt says that no model reviewed its specification, and the report and
the pull request say so.
- The unit run writes `.l4/review-accepted.json` in the unit folder. The implementer's prompt holds the accepted
  findings and the reason. The verifier's judge answers for each finding whether the work addressed it.
- With `merge: auto`, a unit with a `PASS` is not merged while an accepted finding has no `addressed: true` answer and
  no waiver (`l4 yolo waive`). The plan waits with `accepted_finding_open` ([12.4](#124-procedure-a-plan-is-waiting)).
  `merge: human` is unchanged.
- A `PASS` that a person's accepted hold gave reuses the judge's answers of the round before (harness 0.4.7). A judge
  reply that leaves out an accepted finding is asked once more for it.

### 12.3 Procedure: a plan is `stopped`

1. Run `l4 yolo status <plan-id>`. Find `Stop:` and the reason code.
2. Find the code in the table below. Do the action in the column `Clear it`.
3. Run the command in the column `Then`.

The command `l4 yolo resume` is refused with exit 2 while the cause is still there. For a limit stop, the refusal stays until you give an option `--extend-…`, because the figures already include the attempt that stopped the plan. The refusal names the command to
run first. A stopped plan dispatches and merges nothing. This includes later units that do not depend on the failed
unit.

| Stop reason | Cause | Clear it | Then |
|---|---|---|---|
| `unit_halted` | The current unit is `halted` ([7.2](#72-halted)). | `l4 retry --unit <unit> --reason "<why>"` | `l4 yolo resume <plan-id> --reason "<why>"` |
| `unit_escalated` | The current unit is `escalated` ([7.3](#73-escalated)). | `l4 retry --unit <unit> --reason "<why>"` | `l4 yolo resume <plan-id> --reason "<why>"` |
| `unit_abandoned` | A person closed the PR of the current unit with no merge ([7.13](#713-a-pr-closed-without-a-merge-or-a-deleted-unit-branch)). | Open the PR again, or run `l4 restart --unit <unit> --reason "<why>"` | `l4 yolo resume <plan-id> --reason "<why>"` |
| `unit_rejected` | The harness refuses the spec of the current unit ([7.8](#78-rejected-unit-exit-14)). `l4 retry` does not move a rejected unit, and a resume cannot clear this stop. | Fix the cause. If it is the spec, correct it (on the unit branch, or on the target when the unit has no branch), push it, and the next run stops the plan with `inputs_changed` and CI reviews the plan. If it is the configuration (for example an empty `gates.test.command`), set it: there is nothing to review. | A person runs `l4 yolo activate <plan-id> --reason "<why>"`. The plan dispatches the unit, and the next run of the unit reads the corrected spec. You do not need `l4 restart`. If the unit is rejected again, the plan stops again with `unit_rejected`. |
| `merge_refused` | The forge refused the squash merge (squash merging is off, or a rule blocks it), the push to the target was refused, or the target moved twice for the same attempt (the merge was stale). The reason of the forge is in `l4 yolo status`. A protected branch is a usual cause. | Correct the cause. For example, allow the harness to merge, or, when the forge refuses a squash, set `yolo.merge.method: fast-forward` in `.l4/config.yaml` on the target. | `l4 yolo resume <plan-id> --reason "<why>"`. The resume resets the count of stale merges. The next step tries the merge once more. |
| `capacity_needs_fix` | The current unit parked in `waiting_capacity` twice for the same profiles with none cooling: each failed its probe (a login that expired or was rejected, for example `opencode authentication failed`, or a missing binary). Only a fix ends this wait, and a plan that kept running would spend a run on every trigger. `l4 yolo status` names each profile and its failure. | Renew the secret the profile reads (for example `OPENCODE_API_KEY`) or install the binary, then check with `l4 probe`. | `l4 yolo resume <plan-id> --reason "<why>"`. The next run probes the profiles again. |
| `setup_failed` | The run of the current unit began in a CI job and ended with exit 3: `gates.setup` failed, or no usable sandbox on the runner. The stop names the gate and its log. A local `l4 run` on a computer without a sandbox does not cause it: from 0.4.43 that command exits 3 before it touches anything. Without this stop the plan would dispatch the unit again at every trigger until `limits.max_runs`. | Read the log the stop names, correct the cause (the setup command, a registry login, the sandbox), and push the fix to the target. | `l4 yolo resume <plan-id> --reason "<why>"` |
| `postcheck_failed` | The acceptance profile of a unit failed on the merged target. | Push a fix to the target. | `l4 yolo resume <plan-id> --reason "<why>"`. The check runs again. |
| `batch_failed` | The acceptance profile of a batch failed on the target. | Push a fix to the target. | `l4 yolo resume <plan-id> --reason "<why>"`. The check runs again. |
| `limit_cost` | The plan used `limits.max_cost_usd`. The figure includes the cost of the attempt that stopped the plan. | None. Decide if the plan can cost more. | `l4 yolo resume <plan-id> --reason "<why>" --extend-cost <usd>` |
| `limit_runs` | The plan used `limits.max_runs`. | None. Decide if the plan can use more runs. | `l4 yolo resume <plan-id> --reason "<why>" --extend-runs <n>` |
| `limit_attempts` | A unit used `limits.max_unit_attempts`. The attempts count from the activation: a restart before the plan does not count. A restart after the activation counts as an attempt, and the cost of each attempt stays in the plan. | None. Decide if the unit can have more attempts. | `l4 yolo resume <plan-id> --reason "<why>" --extend-attempts <n>` |
| `limit_deadline` | The time in `limits.deadline` passed. | None. Decide on a new time. | `l4 yolo resume <plan-id> --reason "<why>" --extend-deadline <ISO-time>` |
| `inputs_changed` | A person changed a frozen spec of a unit, or the plan file (the `exclude` list too), after the activation. A person also causes it when the plan file is deleted. `l4 yolo status` names the unit, or `plan` for the plan file. | Check the change. If the plan file was deleted, restore it. A resume cannot clear this reason. | `l4 yolo review <plan-id>`, then `l4 yolo activate <plan-id> --reason "<why>"` |
| `target_missing` | The target branch is not on `origin`. | Create the target branch on `origin` again. | `l4 yolo resume <plan-id> --reason "<why>"` |
| `unit_missing` | The current unit is not in the units of the target any more. A person removed or moved its folder. This is not true for a merged unit: if the folder of a merged unit moved to the archive, the harness integrates the unit. | Put the unit folder back on the target. | `l4 yolo resume <plan-id> --reason "<why>"` |

> **NOTE:** The usage is never reset. A resume, a restart of a unit and a new activation keep the cost, the runs and the
> attempts that the plan used. The harness charges each attempt of a unit on its own. A restart starts a new attempt and
> does not remove the cost of the attempts before it. The attempts of a unit count from the activation. A restart before the plan does not count. To give the plan more, use an option `--extend-…` of `l4 yolo resume`. An active plan takes the same option before it stops
> (`plan.extended`, nothing else changes: the plan is not resumed and no run starts), so a person who sees the plan run out
> does not wait for the stop. Raising a limit is a person's decision: an agent is refused, unless `yolo.extend_by_agents`
> is `true` in `.l4/config.yaml` on the base branch (default `false`). The event records who raised the limit and whether
> the key allowed it.

> **CAUTION:** For `unit_rejected` and `inputs_changed`, the new activation uses the new spec. If you do not want the
> plan to continue, use `l4 yolo cancel <plan-id> --reason "<why>"`.

### 12.4 Procedure: a plan is `waiting`

A waiting plan is not an error. The harness continues by itself when the cause is gone. You do not have to run a
command. To continue at once, run `l4 yolo resume <plan-id> --reason "<why>"`. Run `l4 yolo status <plan-id>` to see the
reason.

| Wait reason | Cause | What to do |
|---|---|---|
| The current unit is `awaiting_human` | A question waits for a person. | Answer it with `l4 questions answer` ([7.1](#71-awaiting_human-a-question-waits-for-you)); it pushes the answer and starts a run. The plan continues by itself at the run that reads the answer, so no resume is needed. Once the answer is pushed, `l4 yolo status` says so, and `l4 yolo resume` starts that run at once. While a question is open, a resume is refused. |
| The current unit is `awaiting_human`, the delegate answered | The delegate pushed an answer and started the next run on `<base>` (`plan: next run on <base>: started`). | Do nothing. The next run's plan step records `plan.resumed` (by the harness) and dispatches the unit, which goes on. If the log says the start was refused or the job has no token, start a run on `<base>` by hand (`l4 yolo resume` starts one at once). |
| The current unit is `awaiting_human`, the delegate escalated (`unit_awaiting_human`) | `l4 yolo status` names the escalated questions and their reasons. The PR has `l4:needs-person`. The plan starts no next run. | Answer each with `l4 questions answer` ([7.1](#procedure-the-delegate-answered-or-escalated)). The plan continues by itself at the run that reads the answer. |
| The current unit is `clarifying` | The clarifier works on a question. | Do nothing. The next run continues. |
| The current unit is `waiting_capacity` | No agent is available ([7.4](#74-waiting_capacity-no-agent-is-available)). | Correct the cause, or `l4 retry --unit <unit> --reason "<why>"`. |
| `waits for <unit> (not integrated)` | A unit that this unit needs is not in the target yet, or its profile did not pass. | With `merge: human`, merge the PR of that unit into the target. Then wait for the next run. |
| `waits for its turn: <unit> runs first (one unit at a time)` | The unit needs nothing that is missing. The plan runs one unit at a time, and `<unit>` is before it. | Do nothing. It starts after `<unit>` is integrated. If `<unit>` is stopped, resolve that unit first. |
| `waits for batch <id> (acceptance)` | The acceptance profile of a batch did not run yet. | Do nothing. The next run does the check. |
| `held by plan <id> (<status>)` | The unit is in a plan file on the target, and the plan is not active. | Activate the plan, or remove the unit from the plan file (see 12.5). |
| `run_not_started` | The last run of the current unit ended before the unit started: a usage error, a worktree or lease failure, a missing CLI. `l4 yolo status` shows the exit and the reason of that run (for example the worktree message) and its `Next:` line repeats the advice below. The harness starts no next run after a run that did not start the unit, so the plan does not loop. | Read the detail. Fix the cause (the configuration, the runner, the unit branch). Do nothing else: the next trigger, a cron run or a push, runs the unit once more (`l4 yolo resume` does the same at once). A run that starts the unit clears the wait; a run that fails to start it again keeps the plan waiting. Each of these runs counts against `max_runs`. |
| `unit_not_started` | The unit is eligible but has nothing the harness can run: no task in its `tasks.md`, or a ledger that cannot be read. `l4 yolo status` shows what the unit waits for. | Fix the unit on its branch (add the task, repair the ledger). The plan continues by itself at the next run when the unit has something to run. `l4 yolo resume` wakes it at once, but the plan waits again if the unit still has nothing to run. |
| `merge_not_ready` | A plan with `merge: auto`: the current unit is in review with a PASS, but the harness cannot merge it. `l4 yolo status` shows the detail, for example `the unit has no pull request`, `the pull request !1 is aimed at <x>, not the target <base>`, `the pull request !1 is closed, not open`, `no hand-off commit H is recorded`, `the unit branch head <sha> is not its recorded hand-off commit H <sha>`, `the repository CI is still running on the hand-off commit <sha>`, `the repository CI failed on the hand-off commit <sha>: <job>`, `no CI of the repository ran on the hand-off commit <sha>` or `the repository CI of the hand-off commit <sha> could not be read`. | Open the PR of the unit, or set its base to the target. Do not push to the unit branch. For a missing H run `l4 retry --unit <id>`. For CI that is running, wait: the plan goes on at the next run. For CI that is red on the hand-off commit, the next sweep records it and the unit is verified again; for a job recorded as red on the base that is now red on H alone, `l4 retry --unit <id>` verifies the unit again. For `no CI of the repository ran` (only with `yolo.merge.require_ci: true`), run the repository's CI on the unit branch or its PR, give the hand-off push a token that starts runs (a push made with `GITHUB_TOKEN` starts none), or set `yolo.merge.require_ci: false`. For a CI that could not be read, check that the token has `checks: read`, `actions: read` and `statuses: read`. A cancelled or held job (a cancelled run, an `action_required` check): re-run it or act on it; the sweep opens no fix round for it. `the required check <name> has not reported on the hand-off commit`: make the check report on the unit branch (GitHub refuses the merge until it does). CI that is not created yet counts as running for ten minutes after the hand-off (the window). In a CI run whose job budget is known, the plan step waits out the rest of the window inside the run (0.4.40): the log says `<unit>: no CI on H yet; waiting up to <N> s for the hand-off window (ends <time>) before merging`, it reads the CI again about every 60 s, and it merges, or records the CI that appeared, without waiting for a later run. A run of yours queues behind that job for at most about ten minutes. When the job's remaining time is too short for the whole window, the step records the wait and starts the next run once, which waits out the rest. A local run, a job whose budget is unknown, `l4 run --unit`, `yolo.merge.require_ci: true` and a named required check that has not reported do not wait: the plan records the wait and the next trigger runs it. A PR head that shows an old sha after a push clears by itself: the harness reads the PR again, three times, five seconds apart, in the run that records the wait. The plan continues at the next run when the merge is ready. The detail is recorded once. |
| `accepted_finding_open` | A plan with `merge: auto`: the current unit is in review with a PASS, but a finding that a person accepted ([12.2a](#122a-procedure-the-review-is-not-ready)) has no `addressed: true` answer of the verifier and no waiver. `l4 yolo status` shows `<unit>: F-… not addressed: <evidence>`, `not answered` (the judge left it out of its reply twice), or `no answer recorded` (a unit adopted in review, verified before the accepted findings reached it, or a `PASS` of an accepted hold on harness 0.4.6 or older, which did not carry the judge's answers into the resumed round). Nothing is pushed. | Read each open finding in the wait. **No answer** (`not answered`, `no answer recorded`): run `l4 retry --unit <unit> --reason "<why>"` so the verifier judges the unit again with the accepted findings in its prompt. **The judge says not addressed and the code must change**: give the fix as feedback (`l4 feedback add --unit <unit> ...`, then the git lines it prints), then `l4 retry --unit <unit> --reason "<why>"`. **The finding needs no handling** (the acceptance's reason gave none, and you checked the code): `l4 yolo waive <plan-id> <F-id> --reason "<why it needs no handling>"`. A person types the plan id; an agent may waive only when `yolo.review.accept_by_agents` is true on the base branch, and passes `--yes`. The waiver is in the plan ledger, the report says who waived it and why, and the harness merges the unit itself at the next run (`--withdraw` takes a waiver back). Merging the pull request yourself also works: the next step integrates a person's merge. A later `PASS` round that addresses every open finding clears the wait by itself. The detail is recorded once. |

With `merge: human`, a PR must be merged into the target. A merge into another branch does not count. The note of the
unit shows `merged into <x>, not the base <base>`.

With `merge: auto`, the harness also refuses to merge a unit if its head changed after the checks. The head to push must
be the tip of the unit branch on `origin` and the head of the PR. If it is not, the harness does not push and does not merge the unit.

The post-merge check applies to each merged unit of the plan that is not integrated, not only to the current unit. If a
person merges a unit that is not the current unit in a plan with `merge: human`, the next step integrates it.

The profile `all` does not run the `e2e` gate if `gates.e2e.serve` is set, and `l4 yolo status` says so. A profile
passes only if at least one required gate other than `setup` ran and passed. If no gate ran, the result is an error and
the plan stops with `postcheck_failed`.

### 12.5 Procedure: cancel a plan

1. Run `l4 yolo cancel <plan-id> --reason "<why>"`.
2. Run `l4 yolo report <plan-id>`. Read what the plan did.

The harness starts no new unit and merges nothing. A unit that is already running finishes its run. The harness does
not merge it. A cancelled plan cannot start again. Make a new plan with a new `<plan-id>`.

A cancelled plan still holds its units. A unit that is in a plan file on the target stays `held by plan <id>
(cancelled)` while the file is there. To release a unit, remove it from the plan file, or remove the file, on `<base>`.
Then the unit is a normal unit again. Use sections 7.1 to 7.15 for it. A plan file that is not valid still holds the
units that the harness can read in its JSON. A file that is not JSON holds nothing.

### 12.6 What the harness does in one run

A CI run makes at most one plan step. A step is one of these:
- one review of a plan;
- one dispatch of a unit;
- one merge, with its post-merge checks;
- one batch check;
- the completion of the plan.

After a step that leaves work, the run starts the next run on `<base>`. A plan of N units takes about 3N runs.

While a plan is active, a unit that is not in the plan gets no new agent work. The sweep still records its merges, its
closed PRs and its labels. `l4 run --unit <unit>` exits 13 for a unit that is not the current unit of the plan, and it
changes nothing.

Three more rules apply:
- A unit that is already in review when the plan reaches it is adopted. The harness records it as dispatched. Then it
  merges the unit (`merge: auto`), or waits for the merge of a person (`merge: human`).
- The harness does not merge a unit that a person removed from the plan file.
- **The delegate pass.** With `delegate.enabled` on `<base>`, a run that leaves a unit of the plan in `awaiting_human`
  runs the delegate pass before it closes (after the clarifier), and the plan step dispatches the planner action
  `delegate` for a unit whose open question has no final delegate record and no deferral in the future. If the delegate
  wrote an answer, the run starts the next run once on `<base>`, also when the plan step waited. If it escalated, no run
  is started and the plan waits with `unit_awaiting_human` ([7.1](#procedure-the-delegate-answered-or-escalated)).
- **Idle runs.** A run of the dispatched unit is *idle* when its ledger holds no agent call (`agent.finished`, or a paid `budget.cost` of the clarifier or System One), no gate
  (`gate.finished`) and no phase change other than into `awaiting_human` or `clarifying`. The harness then records
  `plan.run_idle` and starts no next run, and the run does not count against `max_runs` (`l4 yolo status` shows
  `runs: 3 of 10 (9 idle, not counted)`). It stops a plan from spending its runs on a unit that has nothing to do. A run
  that did not start the unit, a run that parked it in `waiting_capacity` and a step that dispatches nothing are
  unchanged: the first two count, the third charges nothing. The next trigger after an idle run is a person's command,
  the delegate's start, a push or the schedule.
- An error that the harness did not expect in the plan step does not fail the run of the other units. The units of the
  plan stay held. The next run tries the step again.

### 12.7 Reports, receipts and promotion

- When the plan completes, and at each stop, the harness writes `report.md`. It is in the plan ref and in
  `.l4-out/yolo/`. Run `l4 yolo report <plan-id>` to read it.
- Each integrated unit has a receipt in `receipts/<unit-name>.json` in the plan ref.
- The report says `Promotion to <branch> was not performed`. The harness never pushes, never opens a PR and never merges
  to the promotion branch. A person promotes the target by hand.

### 12.8 Procedure: make or change a plan

Use this procedure to make a new plan file, or to change a plan after you add or remove a spec.

1. Run `l4 yolo draft <plan-id>`. The command writes `.l4/plans/<plan-id>.json` in your working tree. It lists each spec
   that no plan lists in the batch `unplanned`, with no dependency. It puts a finished spec in `exclude`. It does not
   commit, push or call a model. It refuses a file that exists.
2. Edit the file. Move the units into batches. Add `depends_on` only where a spec uses something that another spec
   introduces or changes. Give each `exclude` entry a reason that a person can check.
3. Run `l4 yolo check <plan-id> --worktree`. Correct each finding. It prints the order. Without the harness installed,
   run `python3 scripts/validate_plan.py` (the skill has the same file in `plugins/l4/skills/l4/scripts/`); it prints the
   order and the waves. A wave shows what could run together. The plan runs one unit at a time.
4. Commit and push the plan file. Write one line of evidence for each dependency in the commit message.
5. Run `l4 yolo check <plan-id>`. It reads the pushed plan. Correct each finding.
6. Run `l4 yolo review <plan-id>`, then read it (12.2).
7. A person runs `l4 yolo activate <plan-id> --reason "<why>"`.

To update a plan that exists, run `l4 yolo draft <plan-id> --update` and do steps 2 to 7 again. The command adds each new
spec to `unplanned` and keeps all other edits. It names a unit that is gone as `gone: <id>` and does not remove it.

> **WARNING:** A change of the file of an active plan stops the plan with `inputs_changed`. The plan keeps its usage. A
> person must review and activate the plan again. A spec that has no order with the active plan can go in a new plan.
> Only one plan can be active on a target.

An agent can do steps 1 to 5 with the skill reference `references/plan.md`. The agent does not activate, resume or cancel
a plan.

## 13. Reading the history (`l4 kg`)

The `l4 kg` commands let you read the history of all units of one repository. You start them by hand. No run, no
sweep and no agent starts them. They never change a unit. They never call a model, a forge or the network.

Use them to find mistakes that repeat across units, to see what followed a lesson, and to choose between `l4 retry`
and `l4 restart`. The numbers are small in most repositories. Each line of a report shows its *n*. Read the *n*
before you act on a number.

### 13.1 What each command does

| Command | What it does |
|---|---|
| `l4 kg build` | Builds the index of the history. It prints what it read and what it skipped. |
| `l4 kg report [--out <path>] [--min-units <n>]` | Prints a markdown report. It builds the index first when the index is missing or old. `--min-units` is the least number of units for a repeated pattern. The default is 2. |
| `l4 kg why <id>` | Explains one record. For a unit, it prints the timeline of the unit. For `F-<8 hex>`, `L-<8 hex>`, a run id or `<unit>#Q-<n>`, it prints the records next to it. An unknown id stops with exit 2 and lists the forms that work. |
| `l4 kg propose [--min-units <n>] [--dry-run]` | Writes a draft lesson to the inbox for each repeated pattern that no lesson covers. A person finishes the draft. |

The report has these sections, in this order: coverage, lessons, repeated attempt failures, repeated findings, gate
candidates, spec-gap hotspots, profiles by role, and stops. An empty section says `none (n = 0)`. A section that
matches records by their text says `approximate`.

The lesson section shows what followed a lesson. It does not show what the lesson caused.

### 13.2 What the commands read

The commands read only objects that are committed in git:

- the base branch, which includes the OpenSpec archive and the Kiro specs;
- the unit branches `origin/<branch prefix><framework>/<name>`;
- the lock refs, which hold the ledger lines that are not pushed yet;
- the local refs `refs/l4/attempts/<framework>/<name>/<n>`, which hold the old attempts of a restarted unit;
- the lessons file and its `_archive/` folder.

The commands never run `git fetch`. They never write a ref, the git index or a tracked file. An input that is corrupt,
too large or not a regular file is skipped. The coverage section counts each skip by its reason.

### 13.3 Where the index is

The index is a set of three files. It is not in the repository.

1. Find the cache root. It is `$L4_CACHE`, and the default is `~/.cache/l4/`.
2. Open the folder `kg/<key>/` in the cache root. The key is 16 hex digits of the hash of the path of the repository.
3. Read `manifest.json` for the refs that the build read, the counts and the skips.

Each repository has its own folder. A command never reads the index of another repository.

> **NOTE:** If `L4_CACHE` points inside the repository, the command stops with exit 2. Set `L4_CACHE` to a folder
> outside the repository.

You can delete the folder at any time. The next `l4 kg report` builds the index again. The same refs give the same
files. If a build fails, it leaves the last complete index as it was.

### 13.4 Fetch the old attempts of a restarted unit

The report cannot read an attempt that is not on your computer. The coverage section counts it as
`attempt_not_local`, and prints the command that fetches it.

1. Run `git fetch origin 'refs/l4/attempts/*:refs/l4/attempts/*'`.
2. Run `l4 kg report` again.
3. Make sure that the coverage section no longer shows `attempt_not_local`.

### 13.5 Save a report

By default, the report goes to the terminal.

1. Run `l4 kg report --out .l4-out/kg/report.md`.
2. Open the file.

> **CAUTION:** `--out` inside the repository must name a path that git ignores. Otherwise the command stops with exit 2
> and writes nothing. The folder `.l4-out/` is ignored. A path outside the repository also works.

### 13.6 Promote a draft to a lesson

`l4 kg propose` writes a draft. It does not write a lesson. It does not stage or commit. It writes two files to
`.serena/memories/inbox/kg-<date>/`: the draft `<L-id>.md` and the evidence `<L-id>.evidence.md`. A draft quotes only
failure classes, titles of deterministic findings, gate names, rule names and globs. It never quotes a judge finding,
a question, an answer or the output of an agent.

If git does not ignore the inbox folder, the command prints a warning. Add the folder to `.gitignore`.

1. Run `l4 kg propose --dry-run`. Read the list of drafts that the command would write.
2. Run `l4 kg propose`.
3. Open the draft and the evidence file.
4. Replace the line that starts with `TODO(person):` with your advice for the agent.
5. Change the scope globs if the scope is too wide.
6. Switch to `<base>`. Do not use a unit branch.
7. Run `l4 lessons promote <L-id>`. Read the lesson and its scope. Answer the question.
8. Make sure that the output shows the commit `chore(memory): lesson <L-id> promoted [skip ci]`.
9. Push the commit.

The command refuses with exit 2, and writes nothing, in these cases:

- The draft still has its `TODO(person):` line, or the body is empty.
- The draft is not one valid lesson, or its id does not match its dedupe key.
- HEAD is detached, or HEAD is on a branch under `forge.branch_prefix`. A commit to `.serena/memories/harness/` on a
  unit branch is a protected-path blocker. Promote on `<base>`.
- A file is staged, or the lessons file has changes that you did not commit.
- `memory.enabled` is `false`.
- There is no terminal and you did not use `--yes`.

Use `--from <dir>` when two inbox folders hold the same id. Use `--no-commit` to write the lesson and to keep the draft.
The command then prints the two git lines that finish the work.

The harness injects the lesson into a later task when the paths of the task match the scope of the lesson. A lesson
with no scope goes to every task.

### 13.7 Where a report may be saved

> **WARNING:** A report from a client repository must never go into the `docs/live/` folder of the harness. It holds
> the text of the client's units.

A report from a test repository can go into `docs/live/` after one check. Run `scripts/dev/scrub.py check`. Save the
report only when the check is clean.

## 14. Changes from a shared OpenSpec store (`l4 store`)

Some changes concern more than one repository. Their specs live in a shared OpenSpec store. L4 runs only the changes of
your repository. The `l4 store` commands bring your part of a store change into your repository. After that, you work as
usual: review, plan, run, archive.

### 14.1 Set up

Add the store to `.l4/config.yaml` (the key is `spec.openspec.store`):

```yaml
spec:
  openspec:
    store:
      id: team-plans                     # the `id` in the store's .openspec-store/store.yaml
      remote: git@host:group/plans.git
      ref: main                          # a branch
      component: web-app                 # the name of this repository in the store
```

Do not put a password or a token in `remote`. L4 uses your own git credentials and does not prompt.

In the store, mark each task group of your repository. The marker is the first line under the `## ` heading:

```markdown
## 1. Web page
<!-- l4:component=web-app -->

- [ ] 1.1 Show the plan
```

A group without a marker belongs to no repository (gates, production, sign-off).

### 14.2 Procedure: import a change

1. Run `l4 store list`. It shows the open changes and your open tasks in each.
2. Run `l4 store import <name>`. If the change also has tasks of another repository, add `--spec <capability>` for each
   spec that is yours. The command tells you the names.
3. Read the files. The command lists them, and names the groups that it left out.
4. Commit the files and open a pull request.

The command refuses a change with an open gate (group 0), a change that needs a review and has none, and a change that
you have already. It writes all files or none.

> **WARNING:** The text of the store is now part of your repository. If the store is private and your repository is not,
> do not push it.

To read a local clone of the store, add `--store-dir <path>` (and `--store-ref <commit>`). The clone does not change.

### 14.3 Procedure: return the done tasks

Do this after your work is merged.

1. Run `l4 store return <name> --evidence "<pull request link>" --output return.patch`.
2. In a clone of the store, on a new branch, run `git am return.patch`. Open a pull request there.

Or run the command with `--push`. It pushes the branch `l4-return/<name>-<component>` to the store. You open the pull
request. L4 does not merge it, and it does not archive a change in the store.

The command refuses when the store has archived the change, or when the text of a task has changed there. Then agree the
tasks with the owner of the store and tick them by hand.
