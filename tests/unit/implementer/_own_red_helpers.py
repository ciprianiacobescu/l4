"""Ledger events and red commits of a task's earlier red steps, for the tests of `own_red` and of green's ids."""

from datetime import UTC, datetime

from l4.state.ledger import LedgerEvent
from l4.vcs.git import Git

from ..verifier._integrity_helpers import Repo

STAMP = datetime(2026, 11, 29, tzinfo=UTC)
A1 = "tests.test_widget::test_a1"
A2 = "tests.test_widget::test_a2"
A3 = "tests.test_widget::test_a3"
A4 = "tests.test_widget::test_a4"


def ev(seq: int, kind: str, **data: object) -> LedgerEvent:
    return LedgerEvent(STAMP, "r-20261129T0000Z-aaaa", "openspec:x", seq, kind, data)


def git_of(repo: Repo) -> Git:
    return Git(repo.path, environ=repo.environ)


def red_commit(repo: Repo, task: str = "A", *, text: str | None = None) -> str:
    """A red commit of `task` on the current branch (its first parent is the branch tip)."""
    repo.write({"tests/test_widget.py": text if text is not None else f"def test_{task.lower()}():\n    assert 0\n"})
    return repo.commit(f"red {task}", task=task, tdd="red")


def two_steps(repo: Repo, *, first_task: str = "A") -> tuple[list[LedgerEvent], str, str]:
    """Two red steps of task A on the branch of the repository, with their `task.red_ok` and `task.red_committed`:
    the first lists A1 and A2, the second A4."""
    base1 = repo.git("rev-parse", "HEAD").strip()
    red1 = red_commit(repo, first_task, text="def test_a1():\n    assert 0\n")
    base2 = red1
    red2 = red_commit(repo, first_task, text="def test_a1():\n    assert 0\n\n\ndef test_a4():\n    assert 0\n")
    events = [
        ev(1, "task.red_ok", task="A", base=base1, tests=[A1, A2]),
        ev(2, "task.red_committed", task="A", base=base1, sha=red1),
        ev(3, "task.red_ok", task="A", base=base2, tests=[A4]),
        ev(4, "task.red_committed", task="A", base=base2, sha=red2),
    ]
    return events, red1, red2
