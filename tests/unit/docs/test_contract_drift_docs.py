"""The docs of contract-drift (L4-CTR-001 to L4-CTR-004, SCN-CTR-01 to SCN-CTR-11)."""

from pathlib import Path

from l4.contracts.cli import NEW_DIFFERENCES, UNREADABLE

ROOT = Path(__file__).resolve().parents[3]


def read(*parts: str) -> str:
    return ROOT.joinpath(*parts).read_text(encoding="utf-8")


def test_the_spec_has_the_requirements_and_scenarios() -> None:
    spec = read("docs", "SPEC.md")
    requirements = [spec.index(f"**L4-CTR-{n:03d}** ") for n in range(1, 5)]
    assert requirements == sorted(requirements)
    scenarios = [spec.index(f"#### SCN-CTR-{n:02d} ") for n in range(1, 12)]
    assert scenarios == sorted(scenarios)


def test_the_runbook_names_the_commands_and_the_exit_codes() -> None:
    section = read("docs", "runbook.md").split("### 10.11 Contract files", 1)[1].split("## 11.", 1)[0]
    for words in ("l4 contracts check", "l4 contracts accept", "--reason", "--source-dir", "An agent cannot run it"):
        assert words in " ".join(section.split()), words
    for code, meaning in ((0, "No new"), (NEW_DIFFERENCES, "nobody accepted"), (UNREADABLE, "could not be read")):
        assert any(line.startswith(f"| {int(code)} |") and meaning in line for line in section.splitlines()), code


def test_the_changelog_names_the_feature() -> None:
    changelog = read("CHANGELOG.md")
    assert "L4-CTR-001" in changelog and "l4 contracts check" in changelog
