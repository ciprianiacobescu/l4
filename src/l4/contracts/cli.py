"""`l4 contracts check` and `l4 contracts accept` (contract-drift D4, D5). They report: no contract file is ever
written. Exit 0: nothing new. 11: a difference that nobody accepted. 3: a contract that could not be read, which
outranks 11."""

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import click

from l4.actor import command_actor
from l4.config.defaults import cache_root
from l4.config.redaction import load_app_config
from l4.config.schema import ContractCfg
from l4.context import AppContext
from l4.contracts import accepted as store
from l4.contracts import source
from l4.contracts.compare import (
    DIFFERS,
    ContractError,
    Difference,
    compare_bytes,
    compare_openapi,
    parse_openapi,
)
from l4.exitcodes import ExitCode, L4Exit, most_severe
from l4.fsutil import UnsafeFile
from l4.redact import Redactor
from l4.vcs.git import Git

NEW_DIFFERENCES = ExitCode.AWAITING_HUMAN  # a person decides: change the copy, or accept
UNREADABLE = ExitCode.DOCTOR_FAILED  # the check could not look
SHOWN_NEW, SHOWN_POINTERS = 50, 3
MAX_PATH, MAX_POINTER, MAX_MESSAGE, MAX_REASON = 200, 120, 300, 300


def safe(redactor: Redactor, text: str, limit: int | None = None) -> str:
    """Text from the files or from git: redacted before it is cut, and without control characters."""
    text = "".join(char if char.isprintable() else "?" for char in redactor.redact_text(text))
    return text if limit is None or len(text) <= limit else text[:limit] + "..."


@dataclass
class Report:
    contract: ContractCfg
    source_commit: str = ""
    repo_commit: str | None = None
    copy_dirty: bool = False
    differences: list[Difference] = field(default_factory=list)
    new: list[Difference] = field(default_factory=list)
    accepted: list[Difference] = field(default_factory=list)
    settled: list[store.Entry] = field(default_factory=list)
    error: str | None = None


def _source_dirs(values: Sequence[str], contracts: Sequence[ContractCfg]) -> dict[str, Path]:
    known = {contract.id for contract in contracts}
    found = {}
    for value in values:
        ident, separator, path = value.partition("=")
        if not separator or not path or ident not in known:
            raise L4Exit(ExitCode.USAGE_ERROR, "--source-dir takes ID=PATH, with the id of a configured contract")
        found[ident] = Path(path).expanduser().resolve()
    return found


def _repository_state(app: AppContext, copy: str, report: Report) -> None:
    git = Git(app.repo, environ=app.environ)
    report.repo_commit = git.rev_parse("HEAD")
    status = git.run("--literal-pathspecs", "status", "--porcelain", "--", copy, check=False)
    report.copy_dirty = status.returncode == 0 and bool(status.stdout.strip())


def _differences(contract: ContractCfg, theirs: bytes, mine: bytes) -> list[Difference]:
    if contract.format == "bytes":
        return compare_bytes(theirs, mine)
    return compare_openapi(parse_openapi(theirs, "source"), parse_openapi(mine, "copy"))


def _look(app: AppContext, contract: ContractCfg, clone: Path | None) -> Report:
    report = Report(contract)
    try:
        _repository_state(app, contract.copy_path, report)
        mine = source.read_copy(app.repo, contract.copy_path)
        where = contract.source
        if clone is None:
            cache = cache_root(app.environ, repo=app.repo)
            got = source.fetch_source(where.remote, where.ref, where.path, cache, environ=app.environ)
        else:
            got = source.read_source_dir(clone, where.ref, where.path, environ=app.environ)
        report.source_commit = got.commit
        report.differences = _differences(contract, got.data, mine)
    except (source.SourceError, ContractError, UnsafeFile, OSError) as exc:
        report.error = str(exc)
    return report


def _sort_out(app: AppContext, report: Report) -> None:
    """Split the differences by what the accepted file says."""
    try:
        entries = store.load(app.repo, report.contract.id)
    except store.AcceptedError as exc:
        report.error = str(exc)
        return
    known = set(entries)
    present = {store.entry_of(difference) for difference in report.differences}
    report.new = [d for d in report.differences if store.entry_of(d) not in known]
    report.accepted = [d for d in report.differences if store.entry_of(d) in known]
    report.settled = sorted(known - present)


# --- output -------------------------------------------------------------------------------------------------------


def _line(redactor: Redactor, difference: Difference) -> str:
    if not difference.method:
        return "the files differ"
    line = f"{difference.kind} {difference.method} {safe(redactor, difference.path, MAX_PATH)}"
    if difference.kind != DIFFERS:
        return line
    shown = [f"{safe(redactor, at, MAX_POINTER)} ({what})" for at, what in difference.pointers[:SHOWN_POINTERS]]
    more = len(difference.pointers) - len(shown)
    return f"{line}: {', '.join(shown)}{f', +{more} more' if more else ''}"


def _block(redactor: Redactor, report: Report) -> list[str]:
    contract = report.contract
    if report.error is not None:
        return [f"{contract.id}: not checked: {safe(redactor, report.error, MAX_MESSAGE)}"]
    repository = report.repo_commit[:12] if report.repo_commit else "no commit"
    dirty = " (the copy has uncommitted edits)" if report.copy_dirty else ""
    ref = safe(redactor, contract.source.ref, MAX_PATH)
    lines = [
        f"{contract.id}: source {ref}@{report.source_commit[:12]}, this repository {repository}{dirty}",
        f"  {len(report.new)} new, {len(report.accepted)} accepted, {len(report.settled)} settled",
    ]
    lines += [f"  {_line(redactor, difference)}" for difference in report.new[:SHOWN_NEW]]
    if len(report.new) > SHOWN_NEW:
        lines.append(f"  and {len(report.new) - SHOWN_NEW} more new (--json prints all)")
    return lines


def _json(report: Report) -> dict[str, Any]:
    def difference(d: Difference) -> dict[str, Any]:
        pointers = [{"pointer": at, "what": what} for at, what in d.pointers]
        return {"kind": d.kind, "method": d.method, "path": d.path, "pointers": pointers}

    contract = report.contract
    return {
        "id": contract.id,
        "format": contract.format,
        "copy": contract.copy_path,
        "source": {"ref": contract.source.ref, "path": contract.source.path, "commit": report.source_commit or None},
        "repository": {"commit": report.repo_commit, "copy_dirty": report.copy_dirty},
        "error": report.error,
        "new": [difference(d) for d in report.new],
        "accepted": [difference(d) for d in report.accepted],
        "settled": [{"kind": e.kind, "method": e.method, "path": e.path} for e in report.settled],
    }


def _exit_code(reports: Sequence[Report]) -> ExitCode:
    codes = [UNREADABLE if r.error is not None else NEW_DIFFERENCES if r.new else ExitCode.OK for r in reports]
    return most_severe(codes)


# --- handlers -----------------------------------------------------------------------------------------------------


def run_check(app: AppContext, *, as_json: bool = False, source_dirs: Sequence[str] = ()) -> ExitCode:
    app, cfg = load_app_config(app)
    clones = _source_dirs(source_dirs, cfg.contracts)
    reports = []
    for contract in cfg.contracts:
        report = _look(app, contract, clones.get(contract.id))
        if report.error is None:
            _sort_out(app, report)
        reports.append(report)
    if as_json:
        document = {"contracts": [_json(report) for report in reports]}
        click.echo(json.dumps(app.redactor.redact_obj(document), indent=2))
    elif not reports:
        click.echo("no contracts are configured (`contracts` in .l4/config.yaml)")
    else:
        for report in reports:
            click.echo("\n".join(_block(app.redactor, report)))
    return _exit_code(reports)


def run_accept(
    app: AppContext, *, contract_id: str, reason: str | None = None, source_dirs: Sequence[str] = ()
) -> ExitCode:
    """Record the present differences of one contract. Every refusal comes before anything is fetched or written."""
    who, marker = command_actor(app.environ)
    if who != "person":
        why = f"{marker} is set" if marker else "there is no terminal on standard input"
        raise L4Exit(ExitCode.USAGE_ERROR, f"contracts accept: only a person may accept a difference ({why})")
    reason = " ".join((reason or "").split())
    if not reason or len(reason) > MAX_REASON:
        raise L4Exit(ExitCode.USAGE_ERROR, f"contracts accept: --reason is needed (at most {MAX_REASON} characters)")
    app, cfg = load_app_config(app)
    clones = _source_dirs(source_dirs, cfg.contracts)
    contract = next((c for c in cfg.contracts if c.id == contract_id), None)
    if contract is None:
        raise L4Exit(ExitCode.USAGE_ERROR, "contracts accept: no configured contract has that id")
    report = _look(app, contract, clones.get(contract.id))
    if report.error is not None:
        click.echo("\n".join(_block(app.redactor, report)))
        return UNREADABLE
    date = datetime.now(UTC).date().isoformat()
    store.save(
        app.repo, contract.id, report.differences,
        reason=safe(app.redactor, reason), source_commit=report.source_commit, date=date,
    )  # fmt: skip
    for difference in report.differences:
        click.echo(f"  {_line(app.redactor, difference)}")
    click.echo(f"{contract.id}: {len(report.differences)} accepted in {store.relpath(contract.id)}; commit that file")
    return ExitCode.OK
