"""The red tests that a task wrote in its own red steps (L4-IMP-123, L4-IMP-124): its window, the ids that stay red, and
the Python tests among them that a person's answer lets red correct in place.

`window` is the run of a task's `task.red_ok` events since its last `task.done` or `tasks.reopened`, in one context (the
unit's own tasks, or one fix unit's), whose red commit is still on the branch. `red_ids` folds the ids of those events
in ledger order, less what a `tests.superseded` record removes: the one fold that green (`tdd.run_green`,
`tdd.resume_red`), red's own-test grant (`own_tests`) and the verifier's expected tests (`ladder._red_green`) read, so
they cannot disagree. `own_tests` is Python-only (decision 5 of answer-red-edit): only the Python guard and AST
exist."""

import re
from collections.abc import Collection, Sequence
from pathlib import PurePosixPath
from typing import Any

from l4.gates.junit import fold_subtest_id
from l4.implementer.earlier_red import is_ancestor, red_committed_sha
from l4.implementer.named_tests import test_id
from l4.implementer.tamper import facts_of
from l4.implementer.test_locate import file_of_id
from l4.security.protected import glob_match
from l4.state.ledger import LedgerEvent, read_ledger
from l4.vcs.authorship import SHA, commit_records, is_harness
from l4.vcs.git import Git
from l4.vcs.unit_base import unit_base_commit

Pair = tuple[str, str]
MAX_LOG_COMMITS = 1000  # how far back the commit of a red step is looked for by its trailers
MAX_TEST_FILE_BYTES = 2 * 1024 * 1024
_REGULAR = ("100644", "100755")


def _context(event: LedgerEvent) -> str | None:
    """The fix unit of an event, None for the unit's own: a fix unit's events carry `fix_unit` (`wb.event_context`)."""
    return event.data.get("fix_unit") or None


def window(events: Sequence[LedgerEvent], task: str, fix_unit: str | None, *, git: Git) -> list[LedgerEvent]:
    """The `task.red_ok` events of `task` in the context `fix_unit` (None: the unit's own tasks) that come after the
    newest `task.done` of the task in that context and `tasks.reopened` that names it, and whose red commit is an
    ancestor of HEAD. A `unit.retried`, `unit.resumed` and `unit.restarted` end nothing. An event without `fix_unit`
    ends the unit's own windows only; no `tasks.reopened` carries a `fix_unit` today and `reopen.is_reopened` skips
    those that do, so none ends a fix unit's window. The red commit is the `sha` of the `task.red_committed` of the
    step, or, when the run ended between the two events, the commit with `L4-TDD: red` for the task whose first parent
    is the step's `base` (`red_sha`)."""
    context = fix_unit or None
    start = 0
    for position, event in enumerate(events):
        if _context(event) != context:
            continue
        done = event.type == "task.done" and event.data.get("task") == task
        reopened = event.type == "tasks.reopened" and context is None and task in (event.data.get("tasks") or ())
        if done or reopened:
            start = position + 1
    steps = [
        (position, event)
        for position, event in enumerate(events)
        if position >= start and event.type == "task.red_ok" and event.data.get("task") == task
        and _context(event) == context
    ]  # fmt: skip
    trailers: dict[str, str] | None = None
    found: list[LedgerEvent] = []
    for position, event in steps:
        sha = red_committed_sha(
            [e for e in events[position + 1 :] if _context(e) == context], task, event.data.get("base")
        )
        if not isinstance(sha, str) or not sha:
            if trailers is None:
                trailers = _red_commits(git, task)
            sha = trailers.get(str(event.data.get("base")))
        if sha and is_ancestor(git, sha):
            found.append(event)
    return found


def red_sha(git: Git, events: Sequence[LedgerEvent], event: LedgerEvent) -> str | None:
    """The red commit of a `task.red_ok` event of `events`: as `window` finds it, or None when there is none on the
    branch."""
    context = _context(event)
    position = next((i for i, e in enumerate(events) if e is event), None)
    if position is None:
        return None
    task, base = event.data.get("task"), event.data.get("base")
    sha = red_committed_sha([e for e in events[position + 1 :] if _context(e) == context], task, base)
    if not isinstance(sha, str) or not sha:
        sha = _red_commits(git, str(task)).get(str(base))
    return sha if sha and is_ancestor(git, sha) else None


def _red_commits(git: Git, task: str) -> dict[str, str]:
    """first parent -> commit, for the commits of the branch that carry `L4-TDD: red` and `L4-Task: <task>`."""
    keys = ("Task", "TDD")
    fmt = "%H%x01%P%x01" + "%x01".join(f"%(trailers:key=L4-{k},valueonly,separator=%x2c)" for k in keys)
    log = git.run("log", f"--max-count={MAX_LOG_COMMITS}", f"--format={fmt}%x02", check=False).stdout
    found: dict[str, str] = {}
    for record in filter(None, (r.strip("\n") for r in log.split("\x02"))):
        sha, parents, key, tdd = (part.strip() for part in record.split("\x01"))
        if tdd == "red" and key == task and parents:
            found.setdefault(parents.split()[0], sha)
    return found


def red_sources(
    events: Sequence[LedgerEvent], *, within: Collection[LedgerEvent] | None = None
) -> dict[str, LedgerEvent]:
    """Test id -> the `task.red_ok` event that lists it last, folded in ledger order as the verifier's expected tests
    are: a `tests.superseded` record removes the ids it lists, except one of reason `named_by_task` (the test still
    exists: it removes none) and one of reason `answer` (it removes its `vanished` ids and none of its `tests`); a
    record without a reason is a stale test, as before; a later `task.red_ok` adds an id again. Every record counts,
    whatever its task. `within`: only these `task.red_ok` events count (the window of a task); None: every one."""
    keep = None if within is None else {id(e) for e in within}
    found: dict[str, LedgerEvent] = {}
    for event in events:
        if event.type == "tests.superseded":
            reason = event.data.get("reason")
            if reason == "named_by_task":
                continue
            listed = event.data.get("vanished") if reason == "answer" else event.data.get("tests")
            for t in listed or ():
                found.pop(fold_subtest_id(str(t)), None)
        elif event.type == "task.red_ok" and (keep is None or id(event) in keep):
            for t in event.data.get("tests") or ():
                found[fold_subtest_id(str(t))] = event
    return found


def red_ids(events: Sequence[LedgerEvent], *, within: Collection[LedgerEvent] | None = None) -> dict[str, str]:
    """Test id -> task of the `red_sources` fold: the one that `ladder._red_green` and green read."""
    return {i: str(e.data.get("task", "")) for i, e in red_sources(events, within=within).items()}


def ledger_events(wb: Any) -> list[LedgerEvent]:
    """The unit's events of every run; a fix unit's go to its parent's run ledger, which this reads too."""
    return read_ledger(wb.worktree / PurePosixPath(wb.ledger_rel).parents[2]).events


def qualified(report_id: str) -> str | None:
    """`module[.Class]::function` of a Python report id, without its parameters; None for the id of another language
    (a path with a slash) or one that is no id of a function."""
    head, sep, tail = report_id.split("[", 1)[0].rpartition("::")
    return f"{head}::{tail}" if sep and head and tail and "/" not in head else None


MAX_WALK = 50  # the commits of a file that `removed_by_person` looks through; more and the id stays required


class Reads:
    """What `removed_by_person` reads of one repository in one call: the files of a commit and the test names of a file
    at a revision, each once."""

    def __init__(self, git: Git) -> None:
        self.git = git
        self._paths: dict[str, list[str]] = {}
        self._names: dict[tuple[str, str], frozenset[str] | str | None] = {}

    def paths(self, rev: str) -> list[str]:
        if rev not in self._paths:
            self._paths[rev] = self.git.run("ls-tree", "-r", "--name-only", rev, check=False).stdout.splitlines()
        return self._paths[rev]

    def text(self, rev: str, file: str) -> str | None:
        """The text of `file` at `rev`; "" when the file is not there; None when it cannot be read (not a regular
        file, over `MAX_TEST_FILE_BYTES`)."""
        if self.git.run("cat-file", "-e", f"{rev}:{file}", check=False).returncode != 0:
            return ""
        raw = self.git.run_bytes("cat-file", "blob", f"{rev}:{file}", check=False)
        if len(raw) > MAX_TEST_FILE_BYTES:
            return None
        return raw.decode("utf-8", errors="replace")

    def holds(self, rev: str, file: str, test: str) -> bool | None:
        """Does `file` at `rev` still hold the test `test`? Python: a test definition with that qualified name
        (`facts_of`); another language: the title that the id carries occurs in the file. A file that is gone does
        not. None when that cannot be told (an unreadable or unparsable file): the caller fails closed."""
        key = (rev, file)
        if key not in self._names:
            text = self.text(rev, file)
            if text is None:
                self._names[key] = None
            elif text == "":
                self._names[key] = frozenset()
            elif file.endswith(".py"):
                facts = facts_of(text)
                self._names[key] = None if facts is None else frozenset(
                    test_id(file, name) for name, f in facts.items() if f.test
                )  # fmt: skip
            else:
                self._names[key] = text
        held = self._names[key]
        if held is None:
            return None
        if isinstance(held, frozenset):
            return qualified(test) in held
        return _title(test) in held


def _title(test: str) -> str:
    """The title of a test of another language: the last segment of the name after `::` (`suite > case`)."""
    name = test.partition("::")[2]
    return re.split(r"\s+(?:>|\u203a)\s+", name)[-1].strip()


def removed_by_person(git: Git, sha: str, test: str, *, reads: Reads | None = None) -> bool:
    """True when a person removed the test `test`, recorded by the red commit `sha` (L4-IMP-124): it no longer exists
    in its file at HEAD, and the first commit after `sha` at which it no longer exists is not the harness's
    (`is_harness`, the author rule that `integrity._last_by_people` reads). The file is found with `file_of_id` among
    the files of `sha`; the walk is `git log --reverse --topo-order --full-history <sha>..HEAD -- <file>` (merges
    included), at most `MAX_WALK` commits, and a file that is gone at a commit is a removal by that commit. A test that
    still exists at HEAD (skipped, say), a removal by a harness step, a removal beyond the cap, a file that cannot be
    found, read or parsed, and a file that no commit touched all leave the id a test to pass (fail closed)."""
    reads = reads or Reads(git)
    file = file_of_id(test, reads.paths(sha))
    if file is None or reads.holds("HEAD", file, test) is not False:
        return False
    records = commit_records(
        git, "--reverse", "--topo-order", "--full-history", f"{sha}..HEAD", "--", f":(literal){file}"
    )
    for record in records[:MAX_WALK]:
        held = reads.holds(record[SHA], file, test)
        if held is None:
            return False
        if not held:
            return not is_harness(record)
    return False


def own_tests(wb: Any, task: Any, events: Sequence[LedgerEvent] | None = None) -> tuple[Pair, ...]:
    """The own tests of `task` (L4-IMP-123): the red ids of its window that are Python tests of a file that matches
    `tdd.test_globs`, that exist in that file at HEAD and that do not exist at the unit's base commit (no base commit
    known: none, and a base file that does not parse: none). A test is matched by its qualified name
    `module[.Class]::function` (`named_tests.test_id`), never by the function name alone. Returns `(path, name)` pairs,
    `name` as `tamper.facts_of` keys it (`Class.test_x` or `test_x`), sorted. `events`: the ledger, read when None."""
    events = ledger_events(wb) if events is None else events
    git: Git = wb.git
    steps = window(events, task.key, wb.event_context.get("fix_unit"), git=git)
    wanted = {q for i in red_ids(events, within=steps) if (q := qualified(i)) is not None}
    if not wanted:
        return ()
    base = unit_base_commit(git, wb.cfg.forge.base_branch)
    if base is None:
        return ()
    rows: dict[str, tuple[str, str]] = {}  # path -> (mode, blob) of every file of HEAD
    for line in git.run("ls-tree", "-r", "HEAD", check=False).stdout.splitlines():
        meta, _, path = line.partition("\t")
        fields = meta.split()
        if len(fields) == 3 and fields[1] == "blob":
            rows[path] = (fields[0], fields[2])
    globs = wb.cfg.tdd.test_globs
    found: set[Pair] = set()
    for path in sorted(_candidate_files(wanted, rows)):
        mode, sha = rows[path]
        if mode not in _REGULAR or not any(glob_match(g, path) for g in globs):
            continue
        head = _facts(git.run_bytes("cat-file", "blob", sha, check=False))
        if head is None:
            continue
        for name, facts in head.items():
            if facts.test and test_id(path, name) in wanted and _absent_at(git, base, path, name):
                found.add((path, name))
    return tuple(sorted(found))


def _candidate_files(wanted: Collection[str], rows: Collection[str]) -> set[str]:
    """The Python files of HEAD that a module part `a.b.Class` of a wanted id can name: the longest prefix `a/b.py` that
    is a file wins for each id (the class chain stays out of the path)."""
    found: set[str] = set()
    for q in wanted:
        parts = q.partition("::")[0].split(".")
        for size in range(len(parts), 0, -1):
            path = "/".join(parts[:size]) + ".py"
            if path in rows:
                found.add(path)
                break
    return found


def _facts(raw: bytes) -> dict[str, Any] | None:
    if not raw or len(raw) > MAX_TEST_FILE_BYTES:
        return None
    return facts_of(raw.decode("utf-8", errors="replace"))


def _absent_at(git: Git, base: str, path: str, name: str) -> bool:
    """True when the test `name` of `path` is not a test at `base`: the file is not there, or it parses and has no such
    test. A base file that does not parse proves nothing, so the test is not absent (fail closed)."""
    if git.run("cat-file", "-e", f"{base}:{path}", check=False).returncode != 0:
        return True
    before = _facts(git.run_bytes("cat-file", "blob", f"{base}:{path}", check=False))
    if before is None:
        return False
    return name not in before or not before[name].test
