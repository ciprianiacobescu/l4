"""`l4 store list`, `import` and `return` (L4-STO-001, -006; store-import D1, D6, D7)."""

import tempfile
from collections.abc import Sequence
from pathlib import Path

import click

from l4.config.redaction import load_app_config
from l4.config.schema import L4Config, StoreCfg
from l4.context import AppContext
from l4.exitcodes import ExitCode, L4Exit
from l4.fsutil import atomic_write_bytes
from l4.store import importer, returns
from l4.store.reader import open_store, shown, usage
from l4.store.select import split_groups

NOT_CONFIGURED = (
    "l4 store needs a store: set spec.openspec.store in .l4/config.yaml (id, remote, ref, component). "
    "It is not set, and without it L4 reads no store."
)


def _say(app: AppContext, text: str, *, err: bool = False) -> None:
    click.echo(app.redactor.redact_text(text), err=err)


def _configured(app: AppContext) -> tuple[AppContext, L4Config, StoreCfg]:
    app, cfg = load_app_config(app)
    if cfg.spec.openspec.store is None:
        raise usage(NOT_CONFIGURED)
    return app, cfg, cfg.spec.openspec.store


def run_store_list(app: AppContext, *, store_dir: Path | None = None, store_ref: str | None = None) -> ExitCode:
    app, _cfg, store = _configured(app)
    snapshot = open_store(store, app.environ, app.repo, store_dir=store_dir, store_ref=store_ref)
    names = snapshot.changes()
    _say(app, f"store {store.id} at commit {snapshot.commit[:12]}: {len(names)} open change(s)")
    for name in names:
        try:
            data = snapshot.change_files(name).get("tasks.md", b"")
            tasks = [t for g in split_groups(data) if g.component == store.component for t in g.tasks]
        except L4Exit as exc:
            _say(app, f"  {name}: cannot be read: {exc}")
            continue
        if not tasks:
            _say(app, f"  {name}: no group for {store.component}")
        else:
            left = sum(not t.done for t in tasks)
            _say(app, f"  {name}: {left} open of {len(tasks)} tasks for {store.component}")
    return ExitCode.OK


def run_store_import(
    app: AppContext, *, change: str, spec: Sequence[str] = (), store_dir: Path | None = None,
    store_ref: str | None = None,
) -> ExitCode:  # fmt: skip
    app, cfg, store = _configured(app)
    name = change
    snapshot = open_store(store, app.environ, app.repo, store_dir=store_dir, store_ref=store_ref)
    root = cfg.spec.openspec.root
    prepared = importer.prepare(snapshot, store, app.repo, root, name, spec)
    try:
        importer.write(prepared, cfg, app.repo, app.environ)
    except OSError as exc:
        raise L4Exit(ExitCode.INTERNAL_ERROR, f"nothing was kept: a file could not be written: {exc}") from None
    _say(app, f"imported {name} from store {store.id} at commit {prepared.commit[:12]} (not committed)")
    for rel in prepared.files:
        _say(app, f"  {rel}")
    _say(app, f"capabilities: {', '.join(prepared.capabilities) or 'none'}")
    if prepared.baselines:
        _say(app, f"baseline specs copied from the store: {', '.join(prepared.baselines)}")
    if prepared.omitted:
        _say(app, "omitted groups (not imported): " + "; ".join(shown(h) for h in prepared.omitted))
    if prepared.reviewed:
        _say(
            app,
            "review: the ticked gates of group 0 are the evidence that a person checked this change; "
            "L4 does not read the verdict in review.md",
        )
    for message in importer.warnings(prepared, root, app.repo):
        _say(app, f"warning: {message}")
    _say(
        app,
        "The store's text is now part of this repository: if the store is private and this repository is not, "
        "do not push it.",
    )
    _say(app, "next: read the files, commit them and open a pull request")
    return ExitCode.OK


def run_store_return(
    app: AppContext, *, change: str, evidence: str, output: Path | None = None, push: bool = False,
    store_dir: Path | None = None, store_ref: str | None = None, no_fetch: bool = False,
) -> ExitCode:  # fmt: skip
    app, cfg, store = _configured(app)
    if push and store_dir is not None:
        raise usage("--push sends to the store's remote and reads it: it is not allowed with --store-dir")
    text = returns.check_evidence(app, evidence)
    base = returns.base_snapshot(app, cfg, fetch=not no_fetch)
    snapshot = open_store(store, app.environ, app.repo, store_dir=store_dir, store_ref=store_ref)
    with tempfile.TemporaryDirectory(prefix="l4-store-") as folder:
        built = returns.build(Path(folder), snapshot, base, cfg, store, change, text, app.environ)
        quiet = output is None and not push  # the patch alone goes to stdout
        if output is not None:
            try:
                atomic_write_bytes(output, built.patch)
            except OSError as exc:
                raise usage(f"--output: cannot write {output}: {exc.strerror}") from None
        if push:
            returns.push(built, store)
        _say(app, f"ticked: {', '.join(built.ticks.done)}", err=quiet)
        if built.ticks.not_done:
            _say(app, f"not done on origin, left open: {', '.join(built.ticks.not_done)}", err=quiet)
        if built.ticks.edited:
            _say(app, f"edited here since the import, not ticked: {', '.join(built.ticks.edited)}", err=quiet)
        if output is not None:
            _say(app, f"patch written to {output}: apply it in a clone of the store with `git am`")
        if push:
            _say(
                app,
                f"pushed the branch {built.branch} to the store. Next: open a pull request from it into {store.ref} "
                "and have it reviewed. L4 does not open or merge it.",
            )
        elif output is None:
            click.echo(built.patch, nl=False)
    return ExitCode.OK
