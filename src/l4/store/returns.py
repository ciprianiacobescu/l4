"""The done tasks of an imported change, prepared for the store (L4-STO-006; store-import D7).

Only what is on the base branch of `origin` counts. The commit is built with git plumbing in a throw-away bare
repository, so no file of the store is checked out and neither the cache nor a local clone gets a branch."""

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from l4.config.schema import L4Config, StoreCfg
from l4.context import AppContext
from l4.exitcodes import ExitCode, L4Exit
from l4.forge.base import fetch_auth_config
from l4.forge.urls import origin_url
from l4.store.importer import RECORD, openspec_parts
from l4.store.reader import CHANGES, Snapshot, check_change_name, quiet_ssh, refused, shown, usage
from l4.store.select import EVIDENCE, StoreTask, parse_tasks
from l4.vcs.git import BOT_IDENTITY, Git, GitError
from l4.vcs.push import PushRejected

MAX_EVIDENCE_CHARS = 500
_HEX = re.compile(r"^[0-9a-f]{40,64}$")
_COMPONENT = re.compile(r"^[A-Za-z0-9]+(?:[-_][A-Za-z0-9]+)*$")


@dataclass(frozen=True)
class Record:
    """`store.json` of an imported change, as far as the return needs it."""

    component: str
    tasks: tuple[tuple[str, str], ...]  # (id, digest)


@dataclass(frozen=True)
class Ticks:
    done: tuple[str, ...]  # the ids ticked now
    not_done: tuple[str, ...]  # not done on the base branch
    edited: tuple[str, ...]  # done there, but with other text than what was imported
    data: bytes  # the store's tasks.md with the ticks


def check_evidence(app: AppContext, evidence: str) -> str:
    text = evidence.strip()
    if not text or len(text) > MAX_EVIDENCE_CHARS or not text.isprintable() or EVIDENCE.strip() in text:
        raise usage(
            f"--evidence must be one line of at most {MAX_EVIDENCE_CHARS} characters, for example a pull request link"
        )
    if app.redactor.redact_text(text) != text:
        raise usage("--evidence looks like it holds a secret; it would be written into the store")
    return text


def base_snapshot(app: AppContext, cfg: L4Config, *, fetch: bool) -> Snapshot:
    """The base branch of `origin`: what was merged."""
    git = Git(app.repo, environ=app.environ)
    base = cfg.forge.base_branch
    ref = f"refs/remotes/origin/{base}"
    if fetch:
        config = fetch_auth_config(cfg, app.environ, origin_url(app.repo, app.environ))
        try:
            git.fetch("origin", refspecs=(f"+refs/heads/{base}:{ref}",), config=config)
        except GitError as exc:
            why = next((line.strip() for line in exc.stderr.splitlines() if line.strip()), "git failed")
            raise L4Exit(
                ExitCode.INTERNAL_ERROR,
                f"could not fetch origin/{base} ({shown(why, 200)}); pass --no-fetch to read the local ref",
            ) from None
    commit = git.rev_parse(ref)
    if commit is None:
        raise usage(f"there is no origin/{base} here: the return reads what was merged on origin")
    return Snapshot(git, commit, "this repository")


def _merged_change(base: Snapshot, root: str, branch: str, name: str) -> str:
    """The folder of the change on the base branch: open, else the newest archived one."""
    changes = "/".join((*openspec_parts(root), "changes"))
    dated = re.compile(rf"\d{{4}}-\d{{2}}-\d{{2}}-{re.escape(name)}")
    if name in base.folders(changes):
        return f"{changes}/{name}"
    if archived := sorted(f for f in base.folders(f"{changes}/archive") if dated.fullmatch(f)):
        return f"{changes}/archive/{archived[-1]}"
    raise refused(
        f"the change {name} is not on origin/{branch} (commit {base.commit[:12]}), neither open nor archived: "
        "merge it first"
    )


def read_record(data: bytes | None, store: StoreCfg, name: str) -> Record:
    if data is None:
        raise refused(f"the change {name} has no {RECORD}: it was not imported with `l4 store import`")
    bad = refused(f"the {RECORD} of {name} is not what `l4 store import` writes")
    try:
        raw = json.loads(data.decode("utf-8"))
        component = raw["component"]
        tasks = tuple((str(t["id"]), str(t["digest"])) for t in raw["tasks"])
        same = raw["store"] == store.id and raw["change"] == name
    except (UnicodeDecodeError, ValueError, KeyError, TypeError, RecursionError):
        raise bad from None
    if not same:
        raise refused(f"the {RECORD} of {name} names another store or change than the configured {store.id!r}")
    if not isinstance(component, str) or not _COMPONENT.fullmatch(component):
        raise bad
    if not tasks or not all(_HEX.fullmatch(digest) for _, digest in tasks):
        raise bad
    return Record(component, tasks)


def _find(tasks: Sequence[StoreTask], ident: str, digest: str) -> tuple[StoreTask | None, bool]:
    """(the task of `ident` with the imported text, whether a task of that number is there at all). A task without a
    number (`#<n>`) is found by its text."""
    numbered = not ident.startswith("#")
    named = [t for t in tasks if t.number == ident] if numbered else [t for t in tasks if t.number is None]
    exact = [t for t in named if t.digest == digest]
    return (exact[0] if len(exact) == 1 else None), numbered and bool(named)


def tick(record: Record, theirs: bytes, mine: bytes, evidence: str) -> Ticks:
    """Tick in `theirs` (the store's tasks.md) what `mine` (the base branch's) has done."""
    store_tasks, own_tasks = parse_tasks(theirs), parse_tasks(mine)
    lines = theirs.split(b"\n")
    starts = [0]  # the byte offset of each line, as the file is before anything is added to it
    for line in lines:
        starts.append(starts[-1] + len(line) + 1)
    done, not_done, edited, changed = [], [], [], []
    for ident, digest in record.tasks:
        task, present = _find(store_tasks, ident, digest)
        if task is None:
            changed.append(f"{ident} ({'its text differs' if present else 'it is not there'})")
            continue
        here, there = _find(own_tasks, ident, digest)
        if here is None or not here.done:
            (edited if here is None and there else not_done).append(ident)
            continue
        if task.done:
            continue  # ticked already
        if task.marker_char != " " or task.marker_offset is None:
            changed.append(f"{ident} (its box is not `[ ]`)")
            continue
        index = task.line - 1
        line = lines[index]
        end = b"\r" if line.endswith(b"\r") else b""
        column = task.marker_offset - starts[index]
        body = line.removesuffix(end)
        ticked = body[:column] + b"x" + body[column + 1 :]
        lines[index] = ticked.rstrip() + f"{EVIDENCE}{evidence})".encode() + end
        done.append(ident)
    if changed:
        raise refused("the store's tasks.md changed since the import, so nothing was ticked: " + "; ".join(changed))
    return Ticks(tuple(done), tuple(not_done), tuple(edited), b"\n".join(lines))


@dataclass(frozen=True)
class Built:
    """A commit on a branch of a throw-away repository."""

    git: Git
    branch: str
    ticks: Ticks
    patch: bytes


def _commit(
    scratch: Path, snapshot: Snapshot, environ: Mapping[str, str], path: str, data: bytes, branch: str, message: str
) -> tuple[Git, bytes]:
    git = Git(scratch, environ={**environ, "GIT_NO_LAZY_FETCH": "1"})
    git.run("init", "--quiet", "--bare", ".")
    quiet_ssh(git, environ)
    source = snapshot.git.run("rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()
    git.run("fetch", "--quiet", "--no-tags", "--depth", "1", source, snapshot.commit)
    git.run("read-tree", snapshot.commit)
    mode = git.run("ls-tree", "--full-tree", snapshot.commit, "--", path).stdout.split()[0]
    hashed = git.run_input_bytes("hash-object", "-w", "--no-filters", "--stdin", data=data).stdout.strip()
    git.run("update-index", "--add", "--cacheinfo", f"{mode},{hashed},{path}")
    tree = git.run("write-tree").stdout.strip()
    identity = (("user.name", BOT_IDENTITY.name), ("user.email", BOT_IDENTITY.email))
    commit = git.run("commit-tree", tree, "-p", snapshot.commit, "-m", message, config=identity).stdout.strip()
    git.run("update-ref", f"refs/heads/{branch}", commit)
    patch = git.run_bytes("format-patch", "-1", "--stdout", "--no-signature", "--no-ext-diff", commit)
    return git, patch


def build(
    scratch: Path, snapshot: Snapshot, base: Snapshot, cfg: L4Config, store: StoreCfg,
    name: str, evidence: str, environ: Mapping[str, str],
) -> Built:  # fmt: skip
    check_change_name(name)
    folder = _merged_change(base, cfg.spec.openspec.root, cfg.forge.base_branch, name)
    record = read_record(base.read(f"{folder}/{RECORD}"), store, name)
    mine = base.read(f"{folder}/tasks.md") or b""
    theirs = snapshot.change_files(name).get("tasks.md")  # refuses an archived or removed change
    if theirs is None:
        raise refused(f"the store's change {name} has no tasks.md any more")
    ticks = tick(record, theirs, mine, evidence)
    if not ticks.done:
        left = f"; not done on origin: {', '.join(ticks.not_done)}" if ticks.not_done else ""
        edited = f"; edited here since the import: {', '.join(ticks.edited)}" if ticks.edited else ""
        raise refused(f"nothing to tick: the store has every task that is done here{left}{edited}")
    branch = f"l4-return/{name}-{record.component}"
    message = (
        f"{name}: tick the tasks done by {record.component}\n\nTasks: {', '.join(ticks.done)}\nEvidence: {evidence}\n"
    )
    path = f"{CHANGES}/{name}/tasks.md"
    git, patch = _commit(scratch, snapshot, environ, path, ticks.data, branch, message)
    return Built(git, branch, ticks, patch)


def push(built: Built, store: StoreCfg) -> None:
    """One new branch on the store's remote: never forced, never the configured `ref`."""
    if built.branch == store.ref:
        raise usage(f"the return branch {built.branch} is the store's own ref: change spec.openspec.store.ref")
    ref = f"refs/heads/{built.branch}"
    try:
        built.git.push(store.remote, [f"{ref}:{ref}"])
    except PushRejected:
        raise refused(
            f"the branch {built.branch} exists on the store's remote with other commits: merge or delete it there, "
            "then run this again"
        ) from None
    except GitError as exc:
        why = next((line.strip() for line in exc.stderr.splitlines() if line.strip()), "git failed")
        raise L4Exit(ExitCode.INTERNAL_ERROR, f"could not push to the store: {shown(why, 200)}") from None
