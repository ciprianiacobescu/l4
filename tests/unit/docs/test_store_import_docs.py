"""The documents of `l4 store` (store-import 5.1): requirements, scenarios, the runbook and the changelog."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def read(*parts: str) -> str:
    return ROOT.joinpath(*parts).read_text(encoding="utf-8")


def test_the_spec_carries_the_requirements_and_every_scenario() -> None:
    spec = read("docs", "SPEC.md")
    part1, part2 = spec.split("# Part II", 1)
    for n in range(1, 7):
        assert f"**L4-STO-00{n} " in part1
    for n in range(1, 16):
        assert f"#### SCN-STO-{n:02d} " in part2
    for command in ("list", "import", "return"):
        assert f"| `l4 store {command}" in part1


def test_the_runbook_and_the_changelog_say_how_to_use_it() -> None:
    runbook = read("docs", "runbook.md")
    assert "(#14-changes-from-a-shared-openspec-store-l4-store)" in runbook
    section = runbook.split("## 14. Changes from a shared OpenSpec store (`l4 store`)", 1)[1]
    for text in ("spec.openspec.store", "<!-- l4:component=", "l4 store list", "l4 store import", "l4 store return",
                 "--spec", "--push"):  # fmt: skip
        assert text in section, text
    unreleased = read("CHANGELOG.md").split("## Unreleased", 1)[1].split("\n## ", 1)[0]
    assert "l4 store import" in unreleased and "spec.openspec.store" in unreleased
