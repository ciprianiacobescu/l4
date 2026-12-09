"""Ledger events and red commits of a task's earlier red steps, for the tests of `own_red` and of green's ids."""

from datetime import UTC, datetime
from types import SimpleNamespace

from l4.state.ledger import LedgerEvent
from l4.vcs.git import Git

from ..verifier._integrity_helpers import Repo, new_repo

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


BASE_FILES = {
    "README.md": "x\n",
    "tests/test_widget.py": (
        "class TestB:\n    def test_foo(self):\n        assert 1\n\n\ndef test_base():\n    assert 1\n"
    ),
}
OWN = (
    "class TestA:\n    def test_foo(self):\n        assert 0\n\n    def test_bar(self):\n        assert 0\n\n\n"
    "class TestB:\n    def test_foo(self):\n        assert 1\n\n\n"
    "def test_base():\n    assert 1\n\n\n"
    "def test_own():\n    assert 0\n\n\n"
    "def test_param():\n    assert 0\n"
)


def workbench_of(repo: Repo, events: list[LedgerEvent], *, base_branch: str = "main", fix_unit: str | None = None):
    return SimpleNamespace(
        git=git_of(repo), worktree=repo.path,
        cfg=SimpleNamespace(
            tdd=SimpleNamespace(test_globs=["tests/**", "**/test_*.*"]), forge=SimpleNamespace(base_branch=base_branch)
        ),
        event_context={"fix_unit": fix_unit} if fix_unit else {},
        events=events,
    )  # fmt: skip


def own_repo(tmp_path, git_environ, own_text: str = OWN, *, fix_unit: str | None = None):
    """The base on `main`; the unit's branch holds task A's red commit, whose events are returned."""
    repo, base = new_repo(tmp_path, git_environ, BASE_FILES)
    repo.git("checkout", "-q", "-b", "unit")
    repo.write({"tests/test_widget.py": own_text})
    red = repo.commit("red A", task="A", tdd="red")
    ids = [
        "tests.test_widget.TestA::test_foo",
        "tests.test_widget.TestA::test_bar",
        "tests.test_widget::test_own",
        "tests.test_widget::test_param[1]",
        "tests.test_widget::test_param[2]",
    ]
    context = {"fix_unit": fix_unit} if fix_unit else {}
    events = [
        ev(1, "task.red_ok", task="A", base=base, tests=ids, **context),
        ev(2, "task.red_committed", task="A", base=base, sha=red, **context),
    ]
    return repo, events
