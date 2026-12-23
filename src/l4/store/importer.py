"""One store change as an ordinary change of this repository (L4-STO-002, -004, -005; store-import D4 to D6).

Everything is read from one commit and every refusal is decided before the first write. What is written is removed
again when a write or the strict validation fails."""

import json
import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import yaml

from l4.config.schema import L4Config, StoreCfg
from l4.fsutil import UnsafeFile, read_inside, reject_symlinks, unlink_inside, write_inside
from l4.specs.base import Framework, UnitRef
from l4.specs.detect import refuse_store_only
from l4.specs.openspec import OpenSpecProvider, intake_errors, purpose_issues
from l4.store.reader import Snapshot, check_change_name, refused, shown, usage
from l4.store.select import MARKER, Group, StoreTask, choose_capabilities, modifies, split_groups

RECORD = "store.json"
MAX_SPEC_BYTES = 512 * 1024
DEFAULT_SCHEMA = "spec-driven"
_SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_DELTA = re.compile(r"^specs/(.+)/spec\.md$")


@dataclass(frozen=True)
class Prepared:
    """What an import will write, decided from one commit of the store and the present working tree."""

    name: str
    commit: str
    files: dict[str, bytes]  # by path from the repository root
    capabilities: tuple[str, ...]
    baselines: tuple[str, ...]  # the main specs written because this repository lacked the capability
    omitted: tuple[str, ...]  # the headings of the groups that were left out
    reviewed: bool  # the store's schema asks for a review


def openspec_parts(root: str) -> tuple[str, ...]:
    parts = PurePosixPath(root).parts
    if not parts or PurePosixPath(root).is_absolute() or ".." in parts:
        raise usage(f"spec.openspec.root must be a relative path inside the repository, got {root!r}")
    return parts


def task_ids(tasks: Sequence[StoreTask]) -> list[str]:
    """A task's number; a task without one is `#<n>` by its place among the imported tasks."""
    return [t.number or f"#{n}" for n, t in enumerate(tasks, 1)]


def _yaml_mapping(data: bytes, what: str) -> dict:
    try:
        loaded = yaml.safe_load(data.decode("utf-8"))
    except (UnicodeDecodeError, yaml.YAMLError, RecursionError, ValueError, MemoryError):
        raise refused(f"the store's {what} cannot be read") from None
    if loaded is None:
        return {}
    if not isinstance(loaded, dict):
        raise refused(f"the store's {what} is not a mapping")
    return loaded


def asks_for_review(snapshot: Snapshot, files: Mapping[str, bytes]) -> bool:
    """Whether the store's schema for the change has a `review.md` artifact. A schema that cannot be told is a
    refusal: a review that was skipped must not look like one that was never asked for."""
    name = _yaml_mapping(files.get(".openspec.yaml", b""), ".openspec.yaml").get("schema")
    if name is None:
        name = _yaml_mapping(snapshot.read("openspec/config.yaml") or b"", "openspec/config.yaml").get("schema")
    name = DEFAULT_SCHEMA if name is None else name
    if not isinstance(name, str) or not _SEGMENT.match(name):
        raise refused("the store names a schema that is not a schema name")
    path = f"openspec/schemas/{name}/schema.yaml"
    data = snapshot.read(path)
    if data is None:
        if name == DEFAULT_SCHEMA:
            return False  # the schema that ships with OpenSpec: it has no review
        raise refused(f"the change uses the schema {name}, and the store has no {path}")
    artifacts = _yaml_mapping(data, path).get("artifacts")
    if not isinstance(artifacts, list):
        raise refused(f"the store's {path} has no list of artifacts")
    return any(isinstance(a, dict) and a.get("generates") == "review.md" for a in artifacts)


def _check_gates(groups: Sequence[Group], files: Mapping[str, bytes], reviewed: bool) -> None:
    gates = [g for g in groups if g.number == 0]
    if open_tasks := [t for g in gates for t in g.tasks if not t.done]:
        listed = "; ".join(shown(t.title) for t in open_tasks)
        raise refused(f"a gate of the change is open (group 0): {listed}")
    if not reviewed:
        return
    if "review.md" not in files:
        raise refused("the change's schema asks for a review, and review.md is missing")
    if not any(g.tasks for g in gates):
        raise refused("the change's schema asks for a review, and tasks.md has no group 0 with ticked gates")


def _available(files: Mapping[str, bytes]) -> dict[str, bytes]:
    found = {}
    for path, data in files.items():
        if match := _DELTA.match(path):
            capability = match.group(1)
            if not all(_SEGMENT.match(part) and ".." not in part for part in capability.split("/")):
                raise refused(f"the store has a capability folder with an unsafe name: {shown(capability)}")
            found[capability] = data
    return found


def _same_text(one: bytes, other: bytes) -> bool:
    def normal(data: bytes) -> bytes:
        return data.removeprefix(b"\xef\xbb\xbf").replace(b"\r\n", b"\n").rstrip()

    return normal(one) == normal(other)


def _local(repo: Path, rel: str) -> bytes | None:
    try:
        found = read_inside(repo, rel, limit=MAX_SPEC_BYTES)
    except UnsafeFile as exc:
        raise refused(f"{rel} of this repository cannot be read: {exc}") from None
    return None if found is None else found[0]


def _baselines(snapshot: Snapshot, repo: Path, base: str, deltas: Mapping[str, bytes]) -> dict[str, bytes]:
    """The main specs to write: a delta that changes requirements applies to the store's text, so this repository
    must hold that text, or nothing of the capability."""
    written = {}
    for capability, delta in deltas.items():
        if not modifies(delta):
            continue
        rel = f"{base}/specs/{capability}/spec.md"
        theirs = snapshot.read(f"openspec/specs/{capability}/spec.md")
        mine = _local(repo, rel)
        if theirs is None and mine is None:
            raise refused(
                f"the change modifies the capability {capability}, and the store has no "
                f"openspec/specs/{capability}/spec.md to start from"
            )
        if mine is None:
            written[rel] = theirs
        elif theirs is None or not _same_text(mine, theirs):
            raise refused(
                f"the capability {capability} has other text here ({rel}) than in the store: the change was written "
                "against the store's text. Make the two agree first"
            )
    return written


def _refuse_existing(repo: Path, parts: tuple[str, ...], name: str) -> None:
    try:
        reject_symlinks(repo, *parts, "changes", "archive")
    except UnsafeFile as exc:
        raise refused(str(exc)) from None
    changes = repo.joinpath(*parts, "changes")
    if os.path.lexists(changes / name):
        raise refused(f"this repository has a change {name} already")
    archive = changes / "archive"
    dated = re.compile(rf"\d{{4}}-\d{{2}}-\d{{2}}-{re.escape(name)}")
    if archive.is_dir() and any(dated.fullmatch(entry.name) for entry in archive.iterdir()):
        raise refused(f"this repository has an archived change {name} already")


def prepare(snapshot: Snapshot, store: StoreCfg, repo: Path, root: str, name: str, specs: Sequence[str]) -> Prepared:
    check_change_name(name)
    parts = openspec_parts(root)
    base = "/".join(parts)
    refuse_store_only(repo, root)
    if not repo.joinpath(*parts).is_dir():
        raise usage(f"this repository has no {base}/ folder: run it in the repository root, after `openspec init`")
    _refuse_existing(repo, parts, name)
    files = snapshot.change_files(name)
    if "tasks.md" not in files:
        raise refused(f"the store's change {name} has no tasks.md")
    groups = split_groups(files["tasks.md"])
    reviewed = asks_for_review(snapshot, files)
    _check_gates(groups, files, reviewed)
    selected = [g for g in groups if g.component == store.component]
    if not selected:
        raise refused(
            f"no group of the change belongs to {store.component}. A group belongs to this repository when the first "
            f"line under its `## ` heading is exactly:\n{MARKER.format(store.component)}"
        )
    tasks = [t for g in selected for t in g.tasks]
    if all(t.done for t in tasks):
        raise refused(f"every task of the groups of {store.component} is done already")
    deltas = _available(files)
    if not deltas:
        raise refused(
            f"the change {name} has no spec delta: L4 implements only what has a scenario to prove. Add one there"
        )
    shared = any(g.component not in (None, store.component) for g in groups)
    capabilities = choose_capabilities(list(deltas), specs, shared=shared)
    baselines = _baselines(snapshot, repo, base, {c: deltas[c] for c in capabilities})
    omitted = tuple(g.heading for g in groups if g.component != store.component)
    folder = f"{base}/changes/{name}"
    written = dict(baselines)
    for part in ("proposal.md", "design.md"):
        if part in files:
            written[f"{folder}/{part}"] = files[part]
    for capability in capabilities:
        written[f"{folder}/specs/{capability}/spec.md"] = deltas[capability]
    text = "# Tasks\n\n" + "\n\n".join(g.text.rstrip("\r\n") for g in selected) + "\n"
    written[f"{folder}/tasks.md"] = text.encode("utf-8")
    written[f"{folder}/.openspec.yaml"] = f"schema: {DEFAULT_SCHEMA}\n".encode()
    record = {
        "version": 1,
        "store": store.id,
        "commit": snapshot.commit,
        "change": name,
        "component": store.component,
        "capabilities": capabilities,
        "tasks": [{"id": i, "digest": t.digest} for i, t in zip(task_ids(tasks), tasks, strict=True)],
        "omitted_groups": list(omitted),
    }
    written[f"{folder}/{RECORD}"] = (json.dumps(record, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    return Prepared(name, snapshot.commit, written, tuple(capabilities), tuple(baselines), omitted, reviewed)


def _missing_folders(repo: Path, rel: str) -> list[str]:
    parts = PurePosixPath(rel).parts[:-1]
    prefixes = ["/".join(parts[: n + 1]) for n in range(len(parts))]
    return [p for p in prefixes if not os.path.lexists(repo / p)]


def _remove(repo: Path, files: Sequence[str], folders: Sequence[str]) -> None:
    for rel in files:
        unlink_inside(repo, rel)
    for rel in sorted(folders, key=len, reverse=True):
        try:
            os.rmdir(repo / rel)
        except OSError:
            continue  # someone else's file is in it


def write(prepared: Prepared, cfg: L4Config, repo: Path, environ: Mapping[str, str]) -> None:
    """Write the files, then `validate --strict`. All of them, or none."""
    root = cfg.spec.openspec.root
    files: list[str] = []
    folders: set[str] = set()
    try:
        for rel, data in prepared.files.items():
            folders.update(_missing_folders(repo, rel))
            files.append(rel)
            write_inside(repo, rel, data)
        folder = repo.joinpath(*openspec_parts(root), "changes", prepared.name)
        provider = OpenSpecProvider(repo, environ, root=root)
        report = provider.validate(UnitRef(Framework.OPENSPEC, prepared.name, folder), strict=True)
        if not report.valid:
            errors = intake_errors(report, cfg.forge.base_branch) or [i.message for i in report.issues]
            raise refused(
                "the imported change does not validate --strict, so nothing was kept:\n"
                + "\n".join(errors or ["openspec gave no detail"])
            )
    except BaseException:
        _remove(repo, files, list(folders))
        raise


def warnings(prepared: Prepared, root: str, repo: Path) -> list[str]:
    """What `validate --strict` accepts and L4 refuses later (L4-OSP-007): a new capability without a Purpose."""
    base = repo.joinpath(*openspec_parts(root))
    return [i.message for i in purpose_issues(base / "changes" / prepared.name, base / "specs")]
