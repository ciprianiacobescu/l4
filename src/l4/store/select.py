"""Which part of a store change belongs to this repository (L4-STO-002; store-import D4). Pure: bytes in, no files."""

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass

from l4.specs.openspec import OPENSPEC_TASK_RE, parse_openspec_tasks
from l4.store.reader import refused, shown

MARKER = "<!-- l4:component={} -->"
_MARKER = re.compile(r"<!-- l4:component=([^ ]+) -->")
_HEADING = re.compile(r"^##[ \t]+(.*?)[ \t]*$")
_TITLE = re.compile(r"^#[ \t]")
_NUMBER = re.compile(r"^(\d+)(?!\d)")
_FENCE = re.compile(r"^ {0,3}(```|~~~)")
_MODIFIES = re.compile(r"(?i)^##\s+(MODIFIED|REMOVED|RENAMED)\s+Requirements\s*$")


@dataclass(frozen=True)
class StoreTask:
    number: str | None
    title: str
    done: bool
    line: int  # 1-based, in the whole file
    digest: str  # of the title and its continuation lines: neither the tick nor the evidence is part of it
    marker_char: str = " "  # what the brackets hold
    marker_offset: int | None = None  # of that byte, in the data that was parsed


@dataclass(frozen=True)
class Group:
    heading: str  # without the `## `
    number: int | None
    component: str | None
    text: str  # the lines of the group as they are, the heading included
    tasks: tuple[StoreTask, ...]


def _outside_fences(lines: Sequence[str]) -> list[bool]:
    """Per line, whether it is Markdown text: not inside a code block or a multi-line HTML comment."""
    flags, fence, comment = [], "", False
    for line in lines:
        if fence:
            flags.append(False)
            if line.lstrip().startswith(fence):
                fence = ""
        elif comment:
            flags.append(False)
            comment = "-->" not in line
        elif found := _FENCE.match(line):
            flags.append(False)
            fence = found.group(1)
        else:
            flags.append(True)
            comment = "<!--" in line and "-->" not in line.split("<!--")[-1]
    return flags


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" \t\ufeff"))


EVIDENCE = " (evidence: "


def _without_evidence(title: str) -> str:
    """The title of a ticked task without what `l4 store return` added to it."""
    at = title.rfind(EVIDENCE)
    return title[:at].rstrip() if at >= 0 and title.endswith(")") else title


def parse_tasks(data: bytes, offset: int = 0) -> tuple[StoreTask, ...]:
    lines = data.decode("utf-8", "replace").split("\n")
    tasks = []
    for task in parse_openspec_tasks(data):
        first = lines[task.line - 1].rstrip("\r")
        parts = [_without_evidence(task.title) if task.done else task.title]
        for line in lines[task.line :]:
            line = line.rstrip("\r")
            if not line.strip() or _indent(line) <= _indent(first) or OPENSPEC_TASK_RE.match(line):
                break
            parts.append(line.strip())
        digest = hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()
        tasks.append(
            StoreTask(
                task.number, task.title, task.done, task.line + offset, digest, task.marker_char, task.marker_offset
            )
        )
    return tuple(tasks)


def split_groups(data: bytes) -> list[Group]:
    """The level-2 groups of a `tasks.md`. A group has a component only when the first non-blank line under its heading
    is exactly the marker: the heading's text is never used to guess."""
    try:
        lines = data.decode("utf-8").split("\n")
    except UnicodeDecodeError:
        raise refused("the store's tasks.md is not UTF-8") from None
    text = _outside_fences(lines)
    starts = [
        i for i, line in enumerate(lines) if text[i] and (_HEADING.match(line.rstrip("\r")) or _TITLE.match(line))
    ]
    groups = []
    for start, end in zip(starts, [*starts[1:], len(lines)], strict=True):
        heading = _HEADING.match(lines[start].rstrip("\r"))
        if heading is None:
            continue  # a `# ` title ends the group before it
        body = "\n".join(lines[start:end]) + ("\n" if end < len(lines) else "")
        first = next((line.rstrip("\r \t") for line in lines[start + 1 : end] if line.strip()), "")
        marker = _MARKER.fullmatch(first)
        number = _NUMBER.match(heading.group(1))
        groups.append(
            Group(
                heading.group(1),
                int(number.group(1)) if number else None,
                marker.group(1) if marker else None,
                body,
                parse_tasks(body.encode("utf-8"), offset=start),
            )
        )
    return groups


def choose_capabilities(available: Sequence[str], requested: Sequence[str], *, shared: bool) -> list[str]:
    """The spec deltas to take. All of them by default, unless the change is `shared` with another component: then
    they are named, because a criterion of another repository could never be proved here."""
    listed = ", ".join(shown(c) for c in available) or "none"
    if unknown := [c for c in requested if c not in available]:
        raise refused(f"the change has no spec delta for {shown(', '.join(unknown))}; it has: {listed}")
    if requested:
        return sorted(set(requested))
    if shared:
        raise refused(
            "the change also has groups of another component: name this repository's capabilities with --spec "
            f"(repeatable). The change has: {listed}"
        )
    return sorted(available)


def modifies(delta: bytes) -> bool:
    """Whether a spec delta needs a baseline: MODIFIED, REMOVED or RENAMED requirements."""
    lines = delta.decode("utf-8", "replace").removeprefix("\ufeff").split("\n")
    return any(
        ok and _MODIFIES.match(line.rstrip("\r")) for line, ok in zip(lines, _outside_fences(lines), strict=True)
    )
