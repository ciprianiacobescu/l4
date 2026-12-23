"""The pure selection of task groups and capabilities (L4-STO-002; store-import D4)."""

import pytest

from l4.exitcodes import L4Exit
from l4.store.select import choose_capabilities, modifies, split_groups

TASKS = b"""# Tasks

Intro.

## 0. Gates
- [x] 0.1 Review

## 1. web-app page

<!-- l4:component=web-app -->

- [ ] 1.1 Show the plan
      on two lines
- [x] 1.2 Save the plan

### A detail
- [ ] 1.3 More

## 2. web-app is named here but not marked
- [ ] 2.1 Not ours
<!-- l4:component=web-app -->

## 3. Service
<!-- l4:component=api -->
```
## 9. A heading in a code block
<!-- l4:component=web-app -->
```
- [ ] 3.1 Serve
"""


def test_scn_sto_03_the_marker_is_the_first_non_blank_line_under_a_level_2_heading():
    groups = split_groups(TASKS)
    assert [(g.number, g.component) for g in groups] == [(0, None), (1, "web-app"), (2, None), (3, "api")]
    web = groups[1]
    assert web.heading == "1. web-app page" and "### A detail" in web.text
    assert web.text.startswith("## 1. web-app page\n\n<!-- l4:component=web-app -->\n")
    assert [(t.number, t.done) for t in web.tasks] == [("1.1", False), ("1.2", True), ("1.3", False)]


def test_the_digest_covers_the_continuation_lines_and_not_the_tick():
    def digest(data: bytes) -> str:
        return split_groups(data)[1].tasks[0].digest

    assert digest(TASKS) == digest(TASKS.replace(b"- [ ] 1.1", b"- [x] 1.1"))
    assert digest(TASKS) != digest(TASKS.replace(b"on two lines", b"on three lines"))
    assert digest(TASKS) != digest(TASKS.replace(b"Show the plan", b"Show a plan"))
    assert digest(TASKS) == digest(TASKS.replace(b"\n", b"\r\n"))


@pytest.mark.parametrize("marker", ["<!-- l4:component=web-app --> x", "  <!-- l4:component=web-app -->", "Text"])
def test_scn_sto_04_anything_but_the_exact_line_is_no_marker(marker):
    assert split_groups(f"## 1. web-app\n{marker}\n- [ ] 1.1 a\n".encode())[0].component is None


def test_all_capabilities_by_default_when_the_change_is_all_ours():
    assert choose_capabilities(["a", "b"], (), shared=False) == ["a", "b"]


def test_scn_sto_05_the_capabilities_of_a_shared_change_must_be_named():
    with pytest.raises(L4Exit, match=r"(?s)--spec.*a, b"):
        choose_capabilities(["a", "b"], (), shared=True)
    assert choose_capabilities(["a", "b"], ("b", "b"), shared=True) == ["b"]


def test_an_unknown_capability_is_refused():
    with pytest.raises(L4Exit, match="nope"):
        choose_capabilities(["a"], ("nope",), shared=False)


@pytest.mark.parametrize("operation", ["MODIFIED", "REMOVED", "RENAMED"])
def test_a_delta_that_needs_a_baseline(operation):
    assert modifies(f"## {operation} Requirements\n".encode())
    assert not modifies(f"## ADDED Requirements\n```\n## {operation} Requirements\n```\n".encode())
