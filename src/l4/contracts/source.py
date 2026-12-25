"""Reading the source of a contract and the copy of it (contract-drift D2). Nothing is checked out and nothing in
either working tree is written; the other repository's content is untrusted."""

import os
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from l4.fsutil import UnsafeFile, read_regular_file, reject_symlinks
from l4.vcs.git import Git, GitError

MAX_CONTRACT_BYTES = 5 * 1024 * 1024  # of the source and of the copy


class SourceError(Exception):
    """A source or a copy that could not be read."""


@dataclass(frozen=True)
class Source:
    commit: str
    data: bytes


def quiet_environ(environ: Mapping[str, str], repo: Path) -> dict[str, str]:
    """The caller's own credentials, and no question asked: ssh runs in batch mode on top of the command the caller
    configured (`GIT_SSH` names a program without options, so it is left alone)."""
    quiet = {**environ, "GIT_NO_LAZY_FETCH": "1", "GCM_INTERACTIVE": "never"}
    if "GIT_SSH" in quiet and "GIT_SSH_COMMAND" not in quiet:
        return quiet
    command = quiet.get("GIT_SSH_COMMAND")
    if not command:
        configured = Git(repo, environ=environ).run("config", "--get", "core.sshCommand", check=False)
        command = configured.stdout.strip() if configured.returncode == 0 else ""
    quiet["GIT_SSH_COMMAND"] = f"{command or 'ssh'} -o BatchMode=yes"
    return quiet


def _failure(what: str, exc: GitError) -> SourceError:
    lines = [line.strip() for line in exc.stderr.splitlines() if line.strip()]
    said = next((line for line in lines if line.startswith(("fatal:", "error:"))), lines[0] if lines else "")
    return SourceError(f"{what}: {said or f'git exited {exc.returncode}'}")


def _blob(git: Git, commit: str, path: str) -> bytes:
    path = str(PurePosixPath(path))
    listed = git.run_bytes("--literal-pathspecs", "ls-tree", "-z", commit, "--", path).decode("utf-8", "replace")
    for entry in listed.split("\0"):
        meta, _, name = entry.partition("\t")
        if name == path:
            mode, kind, blob = meta.split()
            if kind != "blob" or mode not in ("100644", "100755"):
                raise SourceError("the source file is not a regular file")
            if int(git.run("cat-file", "-s", blob).stdout) > MAX_CONTRACT_BYTES:
                raise SourceError(f"the source file is larger than {MAX_CONTRACT_BYTES} bytes")
            return git.run_bytes("cat-file", "blob", blob)
    raise SourceError("the source commit has no file at source.path")


def fetch_source(remote: str, ref: str, path: str, cache: Path, *, environ: Mapping[str, str]) -> Source:
    """The file at the head of the branch `ref`: one commit fetched into a bare repository that lives for this call.
    The caller has validated `remote` and `ref` (the configuration does)."""
    folder = cache / "contracts"
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder, ignore_cleanup_errors=True) as bare:
        git = Git(Path(bare), environ=quiet_environ(environ, Path(bare)))
        try:
            git.run("init", "--quiet", "--bare")
            git.run(
                "fetch", "--quiet", "--depth", "1", "--no-tags", "--no-recurse-submodules", "--", remote,
                f"+refs/heads/{ref}:refs/l4/source",
            )  # fmt: skip
            commit = git.run("rev-parse", "--verify", "refs/l4/source^{commit}").stdout.strip()
            return Source(commit, _blob(git, commit, path))
        except GitError as exc:
            raise _failure("the source could not be fetched", exc) from None


def read_source_dir(clone: Path, ref: str, path: str, *, environ: Mapping[str, str]) -> Source:
    """The same file from a local clone, at what it last fetched of `origin/<ref>`; no fetch."""
    if not clone.is_dir():
        raise SourceError("--source-dir is not a directory")
    git = Git(clone, environ={**environ, "GIT_NO_LAZY_FETCH": "1"})
    try:
        commit = git.rev_parse(f"refs/remotes/origin/{ref}")
        if commit is None:
            raise SourceError(f"--source-dir has no refs/remotes/origin/{ref} (is it a clone that has fetched it?)")
        return Source(commit, _blob(git, commit, path))
    except GitError as exc:
        raise _failure("--source-dir could not be read", exc) from None


def read_copy(repo: Path, path: str) -> bytes:
    parts = PurePosixPath(path).parts
    try:
        reject_symlinks(repo, *parts)
        return read_regular_file(repo.joinpath(*parts), limit=MAX_CONTRACT_BYTES)
    except UnsafeFile as exc:
        raise SourceError(f"the copy was not read: {str(exc).replace(str(repo) + os.sep, '')}") from None
    except OSError as exc:
        raise SourceError(f"the copy could not be read: {exc.strerror or type(exc).__name__}") from None
