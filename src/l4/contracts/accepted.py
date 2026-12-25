"""`.l4/contracts/<id>.json`: the differences a person accepted (contract-drift D4). The file is protected like the
other files under `.l4/`; only `l4 contracts accept` writes it."""

import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

from l4.contracts.compare import Difference
from l4.fsutil import UnsafeFile, atomic_write_bytes, read_regular_file, reject_symlinks

MAX_ACCEPTED_BYTES = 5 * 1024 * 1024
_FORMAT = 1


class AcceptedError(Exception):
    """An accepted file that cannot be used; nothing is then counted as accepted."""


@dataclass(frozen=True, order=True)
class Entry:
    path: str
    method: str
    kind: str
    digest: str


def relpath(contract_id: str) -> str:
    return f".l4/contracts/{contract_id}.json"


def entry_of(difference: Difference) -> Entry:
    return Entry(difference.path, difference.method, difference.kind, difference.digest)


def load(repo: Path, contract_id: str) -> list[Entry]:
    """The accepted entries; none when there is no file."""
    name = relpath(contract_id)
    try:
        reject_symlinks(repo, *name.split("/"))
        document = json.loads(read_regular_file(repo / name, limit=MAX_ACCEPTED_BYTES))
        if document["version"] != _FORMAT:
            raise ValueError("version")
        entries = [Entry(**item) for item in document["accepted"]]
        if not all(isinstance(value, str) for entry in entries for value in asdict(entry).values()):
            raise ValueError("entry")
    except FileNotFoundError:
        return []
    except (UnsafeFile, OSError, ValueError, KeyError, TypeError, RecursionError):
        raise AcceptedError(f"{name} cannot be read as a list of accepted differences") from None
    return entries


def save(
    repo: Path, contract_id: str, differences: Sequence[Difference], *, reason: str, source_commit: str, date: str
) -> None:
    """Replace the file with exactly these differences."""
    name = relpath(contract_id)
    reject_symlinks(repo, *name.split("/"))
    target = repo / name
    target.parent.mkdir(parents=True, exist_ok=True)
    document = {
        "version": _FORMAT,
        "reason": reason,
        "source_commit": source_commit,
        "date": date,
        "accepted": [asdict(entry) for entry in sorted(map(entry_of, differences))],
    }
    atomic_write_bytes(target, (json.dumps(document, indent=2, sort_keys=True) + "\n").encode("utf-8"))
