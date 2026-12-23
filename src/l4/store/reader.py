"""One commit of a shared OpenSpec store, read with git plumbing and never checked out (L4-STO-003).

The store is another repository's content: every name is checked before it is used, a symbolic link or a submodule is
refused, and sizes and file counts are limited. A local clone (`--store-dir`) is only read (`rev-parse`, `ls-tree`,
`cat-file`): no fetch into it, no checkout, not even `git status`, which may rewrite the index."""

import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import yaml

from l4.config.defaults import cache_root
from l4.config.schema import StoreCfg
from l4.exitcodes import ExitCode, L4Exit
from l4.specs.openspec import CHANGE_NAME
from l4.vcs.git import Git, GitError

MAX_FILES = 200  # in one change
MAX_FILE_BYTES = 512 * 1024
MAX_TOTAL_BYTES = 4 * 1024 * 1024
CHANGES = "openspec/changes"
_ARCHIVED = re.compile(r"^\d{4}-\d{2}-\d{2}-(.+)$")


def refused(message: str) -> L4Exit:
    """The store's content is not ready or not safe to take: exit 14."""
    return L4Exit(ExitCode.REJECTED, message)


def usage(message: str) -> L4Exit:
    return L4Exit(ExitCode.USAGE_ERROR, message)


def shown(text: str, limit: int = 120) -> str:
    """Text of the store as it may be printed: no control characters, bounded."""
    clean = "".join(c if c.isprintable() else "?" for c in text)
    return clean if len(clean) <= limit else clean[: limit - 3] + "..."


def check_change_name(name: str) -> str:
    if not CHANGE_NAME.fullmatch(name) or name == "archive":
        raise usage(f"{shown(name)!r} is not a change name (kebab-case)")
    return name


@dataclass(frozen=True)
class Entry:
    path: str
    mode: str  # git's: 100644, 100755, 120000 (link), 160000 (submodule), 040000 (folder)
    sha: str
    size: int


@dataclass(frozen=True)
class Snapshot:
    git: Git
    commit: str
    where: str = "the store"  # in messages: what was read

    def _list(self, path: str, *, recursive: bool = False) -> list[Entry]:
        args = ["ls-tree", "-z", "-l", "--full-tree", *(["-r"] if recursive else []), self.commit, "--", path]
        found = []
        for record in self.git.run_bytes(*args).split(b"\0"):
            if not record:
                continue
            meta, _, name = record.partition(b"\t")
            mode, _, sha, size = meta.decode("ascii").split()
            try:
                text = name.decode("utf-8")
            except UnicodeDecodeError:
                raise refused("the store holds a file name that is not UTF-8") from None
            found.append(Entry(text, mode, sha, 0 if size == "-" else int(size)))
        return found

    def _blob(self, entry: Entry) -> bytes:
        if entry.mode == "120000":
            raise refused(f"{shown(entry.path)} is a symbolic link in {self.where}")
        if entry.mode == "160000":
            raise refused(f"{shown(entry.path)} is a submodule in {self.where}")
        if entry.mode not in ("100644", "100755"):
            raise refused(f"{shown(entry.path)} is not a file in {self.where}")
        if entry.size > MAX_FILE_BYTES:
            raise refused(f"{shown(entry.path)} is larger than {MAX_FILE_BYTES} bytes")
        return self.git.run_bytes("cat-file", "blob", entry.sha)

    def read(self, path: str) -> bytes | None:
        """The file at `path`, or None when the store has none."""
        entry = next((e for e in self._list(path) if e.path == path), None)
        return None if entry is None else self._blob(entry)

    def folders(self, path: str) -> list[str]:
        return [e.path.rsplit("/", 1)[1] for e in self._list(f"{path}/") if e.mode in ("040000", "120000")]

    def changes(self) -> list[str]:
        """The open changes."""
        return sorted(n for n in self.folders(CHANGES) if n != "archive" and CHANGE_NAME.fullmatch(n))

    def archived(self, name: str) -> bool:
        found = (_ARCHIVED.match(folder) for folder in self.folders(f"{CHANGES}/archive"))
        return any(m and m.group(1) == name for m in found)

    def change_files(self, name: str) -> dict[str, bytes]:
        """Every file of the open change `name`, by its path in the change folder."""
        base = f"{CHANGES}/{check_change_name(name)}"
        top = next((e for e in self._list(base) if e.path == base), None)
        if top is None:
            why = "it is archived there" if self.archived(name) else "there is no such change"
            raise refused(f"the store has no change {name} that is open: {why} (commit {self.commit[:12]})")
        if top.mode != "040000":
            raise refused(f"{base} is a symbolic link or not a folder in {self.where}")
        entries = self._list(f"{base}/", recursive=True)
        if len(entries) > MAX_FILES:
            raise refused(f"{base} holds more than {MAX_FILES} files")
        if sum(e.size for e in entries) > MAX_TOTAL_BYTES:
            raise refused(f"{base} is larger than {MAX_TOTAL_BYTES} bytes")
        return {e.path[len(base) + 1 :]: self._blob(e) for e in entries}


def _environ(environ: Mapping[str, str]) -> dict[str, str]:
    return {**environ, "GIT_NO_LAZY_FETCH": "1"}  # a partial clone must not fetch into itself


def quiet_ssh(git: Git, environ: Mapping[str, str]) -> None:
    """ssh asks on the terminal whatever git was told: batch mode, unless the caller chose their own ssh command."""
    if {"GIT_SSH", "GIT_SSH_COMMAND"} & set(environ):
        return
    if not git.run("config", "--get", "core.sshCommand", check=False).stdout.strip():
        git.env["GIT_SSH_COMMAND"] = "ssh -oBatchMode=yes"


def _local(store_dir: Path, ref: str, environ: Mapping[str, str]) -> Snapshot:
    if not store_dir.is_dir():
        raise usage(f"--store-dir: {store_dir} is not a folder")
    git = Git(store_dir.resolve(), environ=_environ(environ))
    if git.run("rev-parse", "--git-dir", check=False).returncode != 0:
        raise usage(f"--store-dir: {store_dir} is not a git repository")
    done = git.run("rev-parse", "--verify", "--quiet", "--end-of-options", f"{ref}^{{commit}}", check=False)
    if ref.startswith("-") or done.returncode != 0:
        raise usage(f"--store-ref: {shown(ref)!r} names no commit of {store_dir}")
    return Snapshot(git, done.stdout.strip())


def _fetched(cfg: StoreCfg, environ: Mapping[str, str], repo: Path) -> Snapshot:
    """The head of the configured branch, fetched at depth 1 into a bare repository of the runner cache, with the
    caller's own credentials and no prompt."""
    folder = cache_root(environ, repo=repo) / "stores" / hashlib.sha256(cfg.remote.encode()).hexdigest()[:16]
    folder.mkdir(parents=True, exist_ok=True)
    git = Git(folder, environ=_environ(environ), forbid=(repo,))
    if not (folder / "HEAD").is_file():
        git.run("init", "--quiet", "--bare", ".")
    quiet_ssh(git, environ)
    ref = f"refs/heads/{cfg.ref}"
    try:
        depth = ("--quiet", "--depth", "1", "--no-tags", "--no-recurse-submodules")
        git.run("fetch", *depth, cfg.remote, f"+{ref}:{ref}")
    except GitError as exc:
        lines = [line.strip() for line in exc.stderr.splitlines() if line.strip()]
        why = shown(lines[0].removeprefix("fatal: "), 200) if lines else "git failed"
        raise L4Exit(ExitCode.INTERNAL_ERROR, f"could not read the store, branch {cfg.ref}: {why}") from None
    commit = git.rev_parse(ref)
    assert commit is not None  # the fetch above wrote the ref
    return Snapshot(git, commit)


def open_store(
    cfg: StoreCfg, environ: Mapping[str, str], repo: Path, *, store_dir: Path | None = None,
    store_ref: str | None = None,
) -> Snapshot:  # fmt: skip
    """One commit of the store, after a check that it is the configured store."""
    if store_ref is not None and store_dir is None:
        raise usage("--store-ref needs --store-dir: the remote is read at the configured branch")
    local = store_dir is not None
    snapshot = _local(store_dir, store_ref or "HEAD", environ) if local else _fetched(cfg, environ, repo)
    check_identity(snapshot, cfg.id)
    return snapshot


def check_identity(snapshot: Snapshot, expected: str) -> None:
    data = snapshot.read(".openspec-store/store.yaml")
    try:
        loaded = yaml.safe_load(data.decode("utf-8")) if data is not None else None
    except (UnicodeDecodeError, yaml.YAMLError, RecursionError, ValueError, MemoryError):
        loaded = None
    found = loaded.get("id") if isinstance(loaded, dict) else None
    if not isinstance(found, str):
        raise refused("this is not an OpenSpec store: .openspec-store/store.yaml with an `id` is missing")
    if found != expected:
        raise refused(f"the store's id is {shown(found)!r}, not the configured {expected!r} (store.yaml)")
