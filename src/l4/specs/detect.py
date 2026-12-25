"""Which spec frameworks a repository uses (SPEC 4.1): deterministic, from files only.

Nothing here starts a process or opens a socket; `Path.is_dir`/`is_file`/`iterdir` are the whole toolbox. A symlinked
root is not a signal: it would let repository content point detection at files outside the checkout.
M1: spec-providers 4.2 (`primary_framework`).
"""

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import yaml

from l4.config.schema import L4Config
from l4.fsutil import UnsafeFile, read_regular_file, reject_symlinks
from l4.specs.base import SAFE_NAME, ForeignRootError, Framework, NoFrameworkError, SpecProvider, UnitRef

KIRO_SPEC_FILES = ("requirements.md", "bugfix.md", "design.md", "tasks.md")
SPECKIT_SIGNALS = ("memory/constitution.md", "init-options.json", "templates")
_ORDER = (Framework.OPENSPEC, Framework.KIRO)
MAX_OPENSPEC_CONFIG_BYTES = 256 * 1024
MAX_SHOWN_ID = 80


@dataclass(frozen=True)
class DetectionResult:
    frameworks: tuple[Framework, ...]  # supported and active, in `openspec`, `kiro` order
    legacy_openspec: bool  # `openspec/project.md` without a config file: reported, never driven
    speckit: bool  # detected, never driven in v1


def _dir(repo: Path, *parts: str) -> Path | None:
    if not parts or ".." in parts or Path(*parts).is_absolute():
        return None  # a configured root is still repository content: it must stay inside the checkout
    try:
        reject_symlinks(repo, *parts)
    except UnsafeFile:
        return None
    path = repo.joinpath(*parts)
    return path if path.is_dir() else None


def _openspec(repo: Path, root: str) -> tuple[bool, bool]:
    """(modern, legacy)."""
    base = _dir(repo, *Path(root).parts)
    if base is None:
        return False, False
    config = any((base / name).is_file() for name in ("config.yaml", "config.yml"))
    if config:
        return True, False
    if (base / "project.md").is_file():
        return False, True
    return any(_dir(repo, *Path(root).parts, name) for name in ("specs", "changes")), False


@dataclass(frozen=True)
class StoreReference:
    """What `openspec/config.yaml` says about OpenSpec stores."""

    declared: str | None = None  # `store:`
    own_root: bool = False  # `specs/` or `changes/` is here: OpenSpec then ignores `store:`
    references: tuple[str, ...] = ()  # `references:`, the ids

    @property
    def only(self) -> str | None:
        """The store that holds all the specs and changes of this repository (OpenSpec's `store-only`)."""
        return None if self.own_root else self.declared


def _store_id(value: object) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    return "".join(c if c.isprintable() else "?" for c in value.strip())[:MAX_SHOWN_ID]


def store_reference(repo: Path, root: str = "openspec") -> StoreReference:
    """Read from files, by the rule of OpenSpec 1.14.0. A configuration that cannot be read names no store."""
    base = _dir(repo, *Path(root).parts)
    if base is None:
        return StoreReference()
    path = next((base / n for n in ("config.yaml", "config.yml") if (base / n).is_file()), None)
    if path is None:
        return StoreReference()
    try:
        config = yaml.safe_load(read_regular_file(path, limit=MAX_OPENSPEC_CONFIG_BYTES).decode("utf-8"))
    except (UnsafeFile, OSError, yaml.YAMLError, RecursionError, ValueError, MemoryError):
        return StoreReference()
    if not isinstance(config, dict):
        return StoreReference()
    raw = config.get("references")
    ids = (_store_id(r.get("id") if isinstance(r, dict) else r) for r in (raw if isinstance(raw, list) else []))
    own_root = any(_dir(repo, *Path(root).parts, name) for name in ("specs", "changes"))
    return StoreReference(_store_id(config.get("store")), own_root, tuple(i for i in ids if i))


def refuse_store_only(repo: Path, root: str = "openspec") -> None:
    """L4-OSP-002: the units of a store-only repository live elsewhere. Without this it looks like one with no work."""
    if (store := store_reference(repo, root).only) is not None:
        raise ForeignRootError(
            f"{root}/config.yaml keeps this repository's specs and changes in the OpenSpec store {store!r}; L4 runs "
            f"only units of this repository. {STORE_ONLY_FIX}"
        )


STORE_ONLY_FIX = (
    "Keep the changes that L4 implements in this repository's own openspec/changes/ (the store can stay beside it), "
    "or set spec.frameworks without openspec"
)


def kiro_spec_dirs(repo: Path, root: str) -> list[Path]:
    """Directories under the Kiro root that hold at least one of the four spec files, sorted by name."""
    base = _dir(repo, *Path(root).parts)
    if base is None:
        return []
    found = []
    for entry in sorted(base.iterdir(), key=lambda p: p.name):
        if entry.is_symlink() or not entry.is_dir() or not SAFE_NAME.match(entry.name):
            continue
        if any((entry / name).is_file() and not (entry / name).is_symlink() for name in KIRO_SPEC_FILES):
            found.append(entry)
    return found


def _speckit(repo: Path) -> bool:
    base = _dir(repo, ".specify")
    return base is not None and any((base / signal).exists() for signal in SPECKIT_SIGNALS)


def detect_frameworks(
    repo: Path, *, openspec_root: str = "openspec", kiro_root: str = ".kiro/specs"
) -> DetectionResult:
    modern, legacy = _openspec(repo, openspec_root)
    kiro = bool(kiro_spec_dirs(repo, kiro_root))
    frameworks = tuple(f for f, on in ((Framework.OPENSPEC, modern), (Framework.KIRO, kiro)) if on)
    return DetectionResult(frameworks, legacy, _speckit(repo))


def detect_for(cfg: L4Config, repo: Path) -> DetectionResult:
    return detect_frameworks(repo, openspec_root=cfg.spec.openspec.root, kiro_root=cfg.spec.kiro.root)


def active_frameworks(cfg: L4Config, repo: Path) -> tuple[Framework, ...]:
    """`spec.frameworks: auto` is what detection finds; a list names the frameworks and needs no files (a repository
    about to receive its first spec is still configured for one)."""
    if cfg.spec.frameworks == "auto":
        return detect_for(cfg, repo).frameworks
    wanted = {Framework(name) for name in cfg.spec.frameworks}
    return tuple(f for f in _ORDER if f in wanted)


def require_framework(cfg: L4Config, repo: Path) -> None:
    """L4-DET-003: `sdd.enforce` and nothing to drive is exit 14, before any branch or agent call. A store-only
    OpenSpec repository is refused whatever `sdd.enforce` says (L4-OSP-002)."""
    if Framework.OPENSPEC in active_frameworks(cfg, repo):
        refuse_store_only(repo, cfg.spec.openspec.root)
    if not cfg.sdd.enforce or active_frameworks(cfg, repo):
        return
    found = detect_for(cfg, repo)
    if found.legacy_openspec:
        raise NoFrameworkError(
            "OpenSpec < 1.0 layout (openspec/project.md without a config file): run the OpenSpec migration"
        )
    raise NoFrameworkError("no spec framework (OpenSpec or Kiro) was found in this repository; run `l4 init`")


def collect_units(providers: Iterable[SpecProvider]) -> list[UnitRef]:
    """Every unit of every active provider; ids are `<framework>:<name>`, so frameworks never collide."""
    units = [unit for provider in providers for unit in provider.list_units()]
    return sorted(units, key=lambda u: (_ORDER.index(u.framework), u.name))
