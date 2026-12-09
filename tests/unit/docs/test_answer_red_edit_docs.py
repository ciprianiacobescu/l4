"""The documentation of an answer's red edit (L4-QMD-012, L4-IMP-123, L4-IMP-124), as the code of the change has it."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CHANGE = ROOT / "openspec" / "changes" / "answer-red-edit"
REQUIREMENTS = ("L4-QMD-012", "L4-IMP-123", "L4-IMP-124")
SCENARIOS = (
    *(f"SCN-QMD-{n}" for n in range(32, 40)),
    *(f"SCN-IMP-{n}" for n in range(653, 678)),
    *(f"SCN-VER-{n}" for n in range(432, 435)),
)
# the release this change ships in is named by nobody but the orchestrator: the files may name 0.4.62 and older only
OTHER_VERSION = re.compile(r"\b0\.(?:4\.(?:6[3-9]|[7-9]\d)|[5-9]\.\d+)\b")


def read(*parts: str) -> str:
    return ROOT.joinpath(*parts).read_text(encoding="utf-8")


def unreleased() -> str:
    return read("CHANGELOG.md").split("## Unreleased\n", 1)[1].split("\n## ", 1)[0]


def requirement(text: str, name: str) -> str:
    """The paragraph block of a requirement of the SPEC (`**L4-X-n ...`) or of a delta (`### Requirement: L4-X-n`)."""
    start = re.search(rf"^(?:\*\*|### Requirement: ){name}\b", text, flags=re.M)
    assert start, name
    end = re.search(r"^(?:\*\*L4-[A-Z]+-\d+\b|### Requirement: |## )", text[start.end() :], flags=re.M)
    return text[start.start() : start.end() + (end.start() if end else len(text))]


def scenario(text: str, name: str) -> str:
    start = re.search(rf"^#### (?:Scenario: )?{name} ", text, flags=re.M)
    assert start, name
    end = re.search(r"^#### |^### |^## ", text[start.end() :], flags=re.M)
    return text[start.start() : start.end() + (end.start() if end else len(text))]


def texts() -> dict[str, str]:
    """The SPEC and the delta of the change that holds the new requirements: the same text stands in both."""
    return {
        "SPEC": read("docs", "SPEC.md"),
        "delta": (CHANGE / "specs" / "answer-red-edit" / "spec.md").read_text(encoding="utf-8"),
    }


def test_the_spec_holds_each_requirement_once_and_names_it_in_a_scenario() -> None:
    spec = read("docs", "SPEC.md")
    headings = [line for line in spec.splitlines() if line.startswith("#### SCN-")]
    for name in REQUIREMENTS:
        assert len(re.findall(rf"^\*\*{name}\b", spec, flags=re.M)) == 1, name
        assert any(re.search(rf"· .*\b{name}\b", line) for line in headings), name


def test_the_spec_holds_each_scenario_once() -> None:
    spec = read("docs", "SPEC.md")
    for name in SCENARIOS:
        assert len(re.findall(rf"^#### {name} ", spec, flags=re.M)) == 1, name


def test_the_change_table_has_row_147_and_the_template_scenarios_say_red_15() -> None:
    spec = read("docs", "SPEC.md")
    assert len(re.findall(r"^\| 147 \| `answer-red-edit` \|", spec, flags=re.M)) == 1
    assert spec.count("`contract@13+red@15`") >= 4  # SCN-IMP-663 and the three template scenarios
    assert "red template's version SHALL be 13" not in spec
    assert "`fixloop.record_fix_answers`" in re.search(r"^\| 147 \|.*$", spec, flags=re.M).group(0)  # type: ignore[union-attr]


def test_the_changelog_has_an_unreleased_section_above_the_newest_release() -> None:
    changelog = read("CHANGELOG.md")
    assert changelog.index("## Unreleased") < changelog.index("## 0.4.62 (")
    for name in REQUIREMENTS:
        assert name in unreleased(), name
    assert "**Upgrade:**" in unreleased()


def test_no_file_of_the_change_names_the_release() -> None:
    files = {p: p.read_text(encoding="utf-8") for p in CHANGE.rglob("*.md")}
    files[Path("CHANGELOG.md#Unreleased")] = unreleased()
    for path, text in files.items():
        assert not OTHER_VERSION.search(text), path
        assert "KEY" + "-----" not in text, path


def test_the_record_of_a_fix_unit_is_made_by_record_fix_answers_and_an_unreadable_file_is_noted_once() -> None:
    for name, text in texts().items():
        body = requirement(text, "L4-QMD-012")
        assert "`fixloop.record_fix_answers`" in body and "`fixloop._reenter` for a fix unit's" not in body, name
        assert "once per run" in body and "a symlink" in body and "not an answer" in body, name
        case = scenario(text, "SCN-QMD-39")
        assert "larger than the limit" in case and "a symlink" in case and "once" in case, name
        assert "leaves the unit's `questions.md` a symlink" not in case, name


def test_a_protected_test_fails_as_the_verdict_says_and_guard_test_tamper_comes_after_it() -> None:
    for name, text in texts().items():
        for number in (655, 657):
            case = scenario(text, f"SCN-IMP-{number}")
            words = ("`no new test`", "`red broke existing tests`", "`guard.test_tamper")
            reasons = [case.find(word) for word in words]
            assert -1 not in reasons and reasons == sorted(reasons), (name, number)
            assert "stays as it was" in case or "stay as they were" in case, (name, number)
        body = requirement(text, "L4-IMP-123")
        assert "rejected before the verdict" in body and "after `classify_red`" in body, name


def test_the_records_of_a_grant_are_one_per_question_and_the_verifier_exempts_changed_tests_only() -> None:
    for name, text in texts().items():
        body = requirement(text, "L4-IMP-123")
        assert "once per question" in body and "`kept`" in body, name
        assert "one record per question" in body, name
        assert "a file over 2 MiB" in body, name
    spec = read("docs", "SPEC.md")
    ver = requirement(spec, "L4-VER-032")
    assert "changed tests only" in ver and "a deleted test stays the blocker" in ver
    delta = (CHANGE / "specs" / "verifier" / "spec.md").read_text(encoding="utf-8")
    assert "changed tests only" in delta


def test_green_names_every_red_commit_and_records_one_removal_per_id() -> None:
    for name, text in texts().items():
        body = requirement(text, "L4-IMP-124")
        assert "red commits <10 hex>, <10 hex>" in body, name
        assert "one record per dropped id" in body, name
        assert "`manifest.preexisting`" in body and "hung" in body, name
    spec = read("docs", "SPEC.md")
    assert "one event per dropped id" in spec  # the ledger records paragraph


def test_the_design_says_what_the_code_does() -> None:
    design = (CHANGE / "design.md").read_text(encoding="utf-8")
    assert "`own_red.window(events, task, fix_unit, *, git)`" in design
    assert "red_grant(wb, task, base_report)" in design and "`fix_unit`" in design.split("### D2.", 1)[1]
    assert "record_fix_answers(services, fix)" in design and "`_only_answers`" in design
    d3 = design.split("### D3.", 1)[1].split("### D4.", 1)[0]
    assert "before the verdict" in d3 and "after `classify_red`" in d3 and "`refuse_tampering`" in d3
    assert "`manifest.preexisting`" in design.split("### D6.", 1)[1].split("### D7.", 1)[0]
    not_in = design.split("## Not in this change", 1)[1]
    assert "`config_opened`" in not_in and "L4-IMP-041" in not_in and "id alone" in not_in


def test_the_changelog_says_what_the_code_does() -> None:
    text = unreleased()
    assert "before the verdict" in text and "`no new test`" in text
    assert "once per question" in text and "changed tests only" in text
    assert "one record per id" in text and "`vanished`" in text
    assert "once per run" in text


def test_the_runbook_tells_the_operator_what_a_run_does_with_an_answer() -> None:
    runbook = read("docs", "runbook.md")
    assert "records it before it starts the task again" in runbook and "a run that merges your answer" in runbook
    assert "correct a wrong red test of the same task in place" in runbook and "task.red_unfrozen" in runbook
    assert "every red test of the task" in runbook and "task.earlier_red" in runbook


# ---- the review decisions of the orchestrator (1 to 7) ----


def test_only_a_persons_commit_drops_an_earlier_red_id() -> None:  # decision 1
    for name, text in texts().items():
        body = requirement(text, "L4-IMP-124")
        assert "only when a person's commit" in body and "no longer exists in its file at HEAD" in body, name
        assert "first commit after the red commit at which" in body and "newest commit" not in body, name
        assert "50 commits" in body and "fails closed" in body and "test_locate.file_of_id" in body, name
        assert "stays required" in body and "a harness step" in body and "still exists" in body, name
        title = scenario(text, "SCN-IMP-666").splitlines()[0]
        assert "person removed" in title and "moved" in title and "stays required" in title, name
        moved = scenario(text, "SCN-IMP-666")
        assert 'no `tests.superseded{reason: "removed"}`' in moved, name
    design = (CHANGE / "design.md").read_text(encoding="utf-8").split("### D6.", 1)[1].split("### D7.", 1)[0]
    assert "`own_red.removed_by_person`" in design and "is_harness" in design and "test_locate.file_of_id" in design
    assert "the newest commit since that red commit" not in design
    risks = (
        (CHANGE / "design.md")
        .read_text(encoding="utf-8")
        .split("## Risks / Trade-offs", 1)[1]
        .split("## Decisions", 1)[0]
    )
    assert "a test that a harness step removed stays required" in risks and "restore it in their own commit" in risks
    assert 'It is not "only a person\'s commit removes a test"' not in design
    assert "only a person's commit" in unreleased() and "first commit" in unreleased()
    runbook = read("docs", "runbook.md")
    assert "A red test that a person removed is dropped" in runbook and "a step's own move keeps it required" in runbook


def test_a_removed_record_exempts_only_the_qualified_test() -> None:  # decision 3
    spec = read("docs", "SPEC.md")
    delta = (CHANGE / "specs" / "verifier" / "spec.md").read_text(encoding="utf-8")
    for name, body in (("SPEC", requirement(spec, "L4-VER-032")), ("delta", delta)):
        assert "`removed`" in body and "qualified name" in body.split("`removed`", 1)[1], name
        assert "never by the function name alone" in body or "class-insensitive" in body, name


def test_the_prompt_section_says_the_answer_names_the_file() -> None:  # decision 4
    for name, text in texts().items():
        body = requirement(text, "L4-IMP-123")
        assert "names the file of the listed tests" in body, name
        assert "those of them that the answer says are wrong" in body and "only what the answer asks for" in body, name


def test_a_grant_without_an_eligible_answer_does_no_git_work() -> None:  # decision 5
    design = (CHANGE / "design.md").read_text(encoding="utf-8").split("### D2.", 1)[1].split("### D3.", 1)[0]
    assert "before any git work" in design and "`own_tests`" in design


def test_a_problem_of_the_questions_file_is_logged_once_per_run() -> None:  # decision 6
    for name, text in texts().items():
        body = requirement(text, "L4-QMD-012")
        assert "logged once per run" in body, name


def test_scn_qmd_36_says_what_it_does() -> None:  # decision 7
    for name, text in texts().items():
        title = scenario(text, "SCN-QMD-36").splitlines()[0]
        assert "unfreezes nothing" not in title, name
        assert "only an agent's" in title and "correction" in title, name
