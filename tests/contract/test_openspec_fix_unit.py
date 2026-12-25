"""A fix unit against the real pinned OpenSpec (L4_LIVE=1): `skip_specs` and an ADDED `- regression 1` delta both pass
`validate --strict`, and the CLI's own side effects are cleaned up."""

import os
from pathlib import Path

import pytest

from l4.specs.base import DeltaRequirement, DeltaScenario, Finding, SpecDelta
from l4.specs.openspec import OpenSpecProvider
from l4.verifier.fixunit import plan_fix_unit
from l4.verifier.types import FeedbackRef, HumanVerdict, Severity, Verdict, VerifyResult
from l4.verifier.types import Finding as VerifierFinding

pytestmark = pytest.mark.live

PARENT_SPEC = """# Spec Delta

## Purpose
Greeting a named user of the command line tool, with the exact output format of the greeting.

## ADDED Requirements

### Requirement: Greet by name
The system SHALL greet the user by the name given on the command line.

#### Scenario: Named greeting
- **WHEN** the user runs `greet Ada`
- **THEN** the output is `Hello, Ada!`
"""
FINDING = Finding(("F-aaaaaaaa",), "Trim fails", "the name is not trimmed", "major", ("C-11111111",))


@pytest.fixture
def parent(tmp_path: Path):
    repo = tmp_path / "repo"
    change = repo / "openspec" / "changes" / "add-greeting"
    (change / "specs" / "greeting").mkdir(parents=True)
    (change / "specs" / "greeting" / "spec.md").write_text(PARENT_SPEC)
    (change / "tasks.md").write_text("# Tasks\n\n## 1. Greet\n\n- [x] 1.1 greet\n")
    (change / "proposal.md").write_text("# Proposal\n\n## Why\nGreet users by name on the command line.\n")
    (change / ".openspec.yaml").write_text("schema: spec-driven\ncreated: 2026-10-04\n")
    environ = {**os.environ, "L4_CACHE": str(tmp_path / "cache")}
    provider = OpenSpecProvider(repo, environ)
    return repo, provider, provider.list_units()[0]


def test_skip_specs_fix_unit_validates_strict_and_leaves_no_stray_files(parent):
    repo, provider, ref = parent
    fix = provider.create_fix_unit(ref, 1, [FINDING], None)
    assert provider.validate(fix, strict=True).valid
    assert not (repo / "openspec" / "config.yaml").exists()


def test_an_added_regression_requirement_validates_strict(parent):
    repo, provider, ref = parent
    delta = SpecDelta(
        (
            DeltaRequirement(
                "greeting",
                "Greet by name — regression 1",
                (DeltaScenario("Empty name", "- **WHEN** the name is empty\n- **THEN** it refuses", "F-aaaaaaaa"),),
            ),
        )
    )
    fix = provider.create_fix_unit(ref, 1, [FINDING], delta)
    report = provider.validate(fix, strict=True)
    assert report.valid, report.issues
    assert [c.requirement for c in provider.criteria(fix)] == ["Greet by name — regression 1"]


def planned_scenarios(plan) -> list[str]:
    return [s.text for r in plan.delta.requirements for s in r.scenarios] if plan.delta else []


@pytest.mark.parametrize("reason", ["WHEN the name is empty", "refuse an empty name"], ids=["no-then", "prose"])
def test_a_fix_unit_for_a_scenario_without_both_steps_validates_strict(parent, reason):
    """The person's scenario has no WHEN or no THEN step: the plan adds no delta, and the unit passes `--strict`."""
    _, provider, ref = parent
    (criterion,) = provider.criteria(ref)
    rejected = VerifierFinding(Severity.MAJOR, "Empty name", "d", "human", criterion.id)
    result = VerifyResult(ref.id, 1, Verdict.FAIL, "b", "h")
    result.findings = [rejected]
    human = [HumanVerdict("Q-001", rejected.id, "reject", "human", reason, "x")]
    plan = plan_fix_unit([criterion], result, human, ordinal=1, fix_minor=False)
    assert plan.groups and plan.delta is None
    fix = provider.create_fix_unit(ref, 1, plan.groups, plan.delta)
    report = provider.validate(fix, strict=True)
    assert report.valid, report.issues


@pytest.mark.parametrize(
    "item",
    [
        FeedbackRef("FB-001", "behaviour", "Refuse", "refuse it", "a person", when="x <!-- y", then="refuse"),
        FeedbackRef("FB-001", "config", "Greeting", "configure it", "a person", ("src/a.py:1",), env="GREETING"),
    ],
    ids=["behaviour", "config-without-steps"],
)
def test_a_follow_up_validates_strict(parent, item):
    """A follow-up's scenarios: the person's When and Then, or the two that L4 builds for a `config` item."""
    _, provider, ref = parent
    result = VerifyResult(ref.id, 1, Verdict.FAIL, "b", "h")
    result.findings = [VerifierFinding(Severity.MAJOR, f"Feedback {item.id}", item.text, "feedback", feedback=item)]
    plan = plan_fix_unit(provider.criteria(ref), result, [], ordinal=1, fix_minor=False)
    assert planned_scenarios(plan)
    unit = provider.create_follow_up(ref, 1, plan.groups, plan.delta, [(item.id, "0" * 64)])
    report = provider.validate(unit, strict=True)
    assert report.valid, report.issues


@pytest.mark.parametrize("make", ["create_fix_unit", "create_follow_up"])
def test_a_unit_for_a_capability_that_has_a_baseline_validates_strict(parent, make):
    """A follow-up's parent is archived: the capability has a spec, and the delta still carries a `## Purpose`."""
    repo, provider, ref = parent
    baseline = repo / "openspec" / "specs" / "greeting" / "spec.md"
    baseline.parent.mkdir(parents=True)
    baseline.write_text(PARENT_SPEC.replace("# Spec Delta", "# greeting Specification").replace("## ADDED ", "## "))
    scenario = DeltaScenario("Empty name", "- **WHEN** the name is empty\n- **THEN** it refuses", "F-aaaaaaaa")
    delta = SpecDelta((DeltaRequirement("greeting", "Greet by name \u2014 regression 1", (scenario,)),))
    items = [[("FB-001", "0" * 64)]] if make == "create_follow_up" else []
    unit = getattr(provider, make)(ref, 1, [FINDING], delta, *items)
    report = provider.validate(unit, strict=True)
    assert report.valid, report.issues
