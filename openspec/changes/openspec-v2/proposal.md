## Why

L4 pins OpenSpec 1.14.0. The current release is 2.4.2, and features for shared stores and presets exist only there.
Checked on 2026-12-25 with 2.4.2: every command L4 uses still works, and the task lines are counted the same way.

One rule stops the move. Since 1.14.3 a requirement text over 500 characters is a WARNING, and `--strict` fails on it.
1.14.0 reported it as INFO, for main specs only. L4 needs a strict pass before it accepts, verifies or archives a unit,
so most open changes of the repositories that were checked would be refused for their style.

The npm package of OpenSpec 2 also needs Node 22.20.0; the doctor accepts 20.19.

## What Changes

- The length warning no longer makes a strict validation fail. L4 reads it as INFO, as 1.14.0 reported it. Every other
  strict warning still fails.
- The pin moves to OpenSpec 2.4.2, and the minimum Node to 22.20.0.
- The CLI replies that the unit tests use are recorded with 2.4.2 as well.
- **Upgrade:** two rules of the newer OpenSpec do fail a unit: text in a delta that the archive would drop, and a
  scenario without a WHEN (or GIVEN) or a THEN step.

Not included: OpenSpec's skills, lifecycle actions, presets and dedicated store checkouts.
