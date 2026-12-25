"""The comparison of a copied contract with its source (contract-drift D3): pure, two documents in, differences out.

Only structure counts. Wording keywords are dropped by position: a key of a map of names (a property, a header, a
response) is data whatever it is called. Local `$ref`s are followed on both sides at once, so a renamed schema is no
difference and a recursive one ends at its second visit. The files come from another repository: the parse is bounded
and a document that cannot be judged raises `ContractError`, never "no differences"."""

import hashlib
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

import yaml

MAX_NODES = 1_000_000  # of a parsed document, aliases expanded
MAX_DEPTH = 200
METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")

MISSING, EXTRA, DIFFERS = "missing_in_copy", "only_in_copy", "differs"
ONLY_SOURCE, ONLY_COPY, VALUE = "only in source", "only in copy", "value"

_WORDING = frozenset({"description", "summary", "example", "examples", "title", "tags", "operationId", "externalDocs"})
# the keys directly under these are names, not keywords
_NAME_MAPS = frozenset(
    {
        "properties", "patternProperties", "$defs", "definitions", "dependentSchemas", "dependentRequired", "headers",
        "responses", "content", "callbacks", "links", "schemas", "encoding", "variables", "parameters", "scopes",
    }
)  # fmt: skip
_SETS = frozenset({"required", "enum", "type"})  # a list here is a set
_LITERALS = frozenset({"default", "const", "security"})  # the value is data: nothing in it is a keyword

# how a value is read: keys are keywords, keys are names, data, a list that is a set, discriminator.mapping
_NODE, _NAMES, _DATA, _SET, _MAPPING = "node", "names", "data", "set", "mapping"


class ContractError(ValueError):
    """A contract file that cannot be judged. The message never quotes the file."""


@dataclass(frozen=True)
class Difference:
    kind: str  # MISSING, EXTRA or DIFFERS
    method: str  # "" for a bytes contract
    path: str
    pointers: tuple[tuple[str, str], ...]  # (JSON pointer in the operation, ONLY_SOURCE | ONLY_COPY | VALUE)
    digest: str  # of the normalised values that differ: the same difference again has the same digest

    @property
    def key(self) -> tuple[str, str, str]:
        return self.kind, self.method, self.path


# --- parsing ------------------------------------------------------------------------------------------------------


class _Loader(yaml.SafeLoader):
    """SafeLoader that reads JSON as JSON does: only true/false are booleans and a date stays a string."""


_Loader.yaml_implicit_resolvers = {
    first: [(tag, rx) for tag, rx in resolvers if tag not in ("tag:yaml.org,2002:bool", "tag:yaml.org,2002:timestamp")]
    for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
_Loader.add_implicit_resolver(
    "tag:yaml.org,2002:bool", re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"), list("tTfF")
)


def _bound(node: yaml.Node, sizes: dict[int, int], active: set[int]) -> int:
    """The size of the composed document with every alias expanded; an alias into itself or a huge one is refused
    before anything is constructed (a merge key `<<` copies what it names)."""
    if id(node) in sizes:
        return sizes[id(node)]
    if id(node) in active or len(active) >= MAX_DEPTH:
        raise ContractError("is nested too deeply or an alias points into itself")
    children: Iterable[yaml.Node] = ()
    if isinstance(node, yaml.MappingNode):
        children = (part for pair in node.value for part in pair)
    elif isinstance(node, yaml.SequenceNode):
        children = node.value
    active.add(id(node))
    size = 1
    for child in children:
        size += _bound(child, sizes, active)
        if size > MAX_NODES:
            raise ContractError("is too large when its aliases are expanded")
    active.discard(id(node))
    sizes[id(node)] = size
    return size


def parse_openapi(data: bytes, what: str) -> dict[str, Any]:
    """The OpenAPI 3 document in `data` (YAML or JSON); `what` names the file in the error."""
    try:
        loader = _Loader(data.decode("utf-8-sig"))
        try:
            root = loader.get_single_node()
            if root is not None:
                _bound(root, {}, set())
            document = None if root is None else loader.construct_document(root)
        finally:
            loader.dispose()
        if not isinstance(document, dict) or not str(document.get("openapi", "")).startswith("3."):
            raise ContractError("is not an OpenAPI 3 document")
        _operations(document)
    except ContractError as exc:
        raise ContractError(f"the {what} {exc}") from None
    except (yaml.YAMLError, ValueError, TypeError, OverflowError, RecursionError, MemoryError):
        # the parser's own message quotes the file
        raise ContractError(f"the {what} does not parse as YAML or JSON") from None
    return document


# --- reading a document -------------------------------------------------------------------------------------------


def _is_wording(key: str) -> bool:
    return key in _WORDING or key.startswith("x-")


def _resolve(document: dict[str, Any], ref: Any) -> dict[str, Any] | None:
    if not isinstance(ref, str) or not ref.startswith("#/"):
        return None
    node: Any = document
    for part in ref[2:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if isinstance(node, dict):
            node = node[part] if part in node else next((v for k, v in node.items() if str(k) == part), None)
        elif isinstance(node, list) and part.isdecimal() and int(part) < len(node):
            node = node[int(part)]
        else:
            return None
    return node if isinstance(node, dict) else None


def _deref(document: dict[str, Any], node: Any) -> tuple[str | None, Any]:
    """(the last `$ref` followed, what it points to). A remote or dangling `$ref`, or a chain that only points to
    itself, stays as it is written. Keywords beside a `$ref` keep the target as one more member."""
    followed: list[str] = []
    while isinstance(node, dict) and (target := _resolve(document, ref := node.get("$ref"))) is not None:
        beside = {k: v for k, v in node.items() if k != "$ref" and not _is_wording(str(k))}
        if beside:
            # the schema that holds these keywords keeps its own `$ref` as its identity, so a loop through it ends
            return (followed[-1] if followed else None), {**beside, "$target": {"$ref": ref}}
        if ref in followed:
            break
        followed.append(ref)
        node = target
    return (followed[-1] if followed else None), node


def _children(node: dict[Any, Any], mode: str) -> dict[str, tuple[Any, str]]:
    found: dict[str, tuple[Any, str]] = {}
    for raw, value in node.items():
        key = str(raw)
        if mode == _NAMES:
            child = _NODE
        elif mode == _MAPPING:  # discriminator.mapping: a schema by reference or by name
            value = {"$ref": value if str(value).startswith("#/") else f"#/components/schemas/{value}"}
            child = _NODE
        elif mode == _DATA:
            child = _DATA
        elif _is_wording(key):
            continue
        elif key in _NAME_MAPS and isinstance(value, dict):
            child = _NAMES
        elif key == "mapping" and isinstance(value, dict):
            child = _MAPPING
        elif key in _SETS and isinstance(value, list):
            child = _SET
        elif key in _SETS or key in _LITERALS:
            child = _DATA
        else:
            child = _NODE
        found[key] = (value, child)
    return found


def _scalar(value: Any) -> str:
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return json.dumps(value, default=repr)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("ascii")).hexdigest()


class _Fingerprint:
    """A hash of a value as it is compared: the same for a renamed or inlined schema. Each referenced schema is
    hashed once, so the work grows with the document and not with the number of ways through it."""

    def __init__(self, document: dict[str, Any]) -> None:
        self.document = document
        self.done: dict[str, str] = {}
        self.open: dict[str, int] = {}

    def of(self, value: Any, mode: str) -> str:
        ref = None
        if mode == _NODE:
            ref, value = _deref(self.document, value)
        if ref is not None:
            if ref in self.done:
                return self.done[ref]
            if ref in self.open:
                return f"cycle:{len(self.open) - self.open[ref]}"
            self.open[ref] = len(self.open)
        if isinstance(value, dict):
            parts = sorted(_children(value, mode).items())
            result = _sha(json.dumps([[key, self.of(item, child)] for key, (item, child) in parts]))
        elif isinstance(value, list):
            child = _DATA if mode in (_SET, _DATA) else _NODE
            items = [self.of(item, child) for item in value]
            result = _sha(json.dumps(["list", sorted(items) if mode == _SET else items]))
        else:
            result = _sha(_scalar(value))
        if ref is not None:
            del self.open[ref]
            self.done[ref] = result
        return result


class _Walk:
    """Both documents side by side. A pair of values reached through a `$ref` is compared once."""

    def __init__(self, source: dict[str, Any], copy: dict[str, Any]) -> None:
        self.source, self.copy = source, copy
        self.seen: set[tuple[str, str]] = set()
        self.found: list[tuple[str, str, str | None, str | None]] = []

    def _print(self, side: dict[str, Any], value: Any, mode: str) -> str:
        return _Fingerprint(side).of(value, mode)

    def compare(self, a: Any, b: Any, mode: str, pointer: str) -> None:
        if mode == _NODE:
            ref_a, a = _deref(self.source, a)
            ref_b, b = _deref(self.copy, b)
            # only a pair of references can loop: an inline side ends the walk by itself
            if ref_a is not None and ref_b is not None:
                pair = (ref_a, ref_b)
                if pair in self.seen:
                    return
                self.seen.add(pair)
        if isinstance(a, dict) and isinstance(b, dict):
            mine, theirs = _children(a, mode), _children(b, mode)
            for key in sorted(mine.keys() | theirs.keys()):
                at = f"{pointer}/{key.replace('~', '~0').replace('/', '~1')}"
                if key not in theirs:
                    self.found.append((at, ONLY_SOURCE, self._print(self.source, *mine[key]), None))
                elif key not in mine:
                    self.found.append((at, ONLY_COPY, None, self._print(self.copy, *theirs[key])))
                else:
                    (left, left_mode), (right, right_mode) = mine[key], theirs[key]
                    if left_mode == right_mode:
                        self.compare(left, right, left_mode, at)
                    else:  # a list on one side only, for example `type: string` and `type: [string]`
                        self._unequal(left, left_mode, right, right_mode, at)
        elif isinstance(a, list) and isinstance(b, list) and mode != _SET and len(a) == len(b):
            child = _DATA if mode == _DATA else _NODE
            for index, (left, right) in enumerate(zip(a, b, strict=True)):
                self.compare(left, right, child, f"{pointer}/{index}")
        else:
            self._unequal(a, mode, b, mode, pointer)

    def _unequal(self, a: Any, mode_a: str, b: Any, mode_b: str, pointer: str) -> None:
        left, right = self._print(self.source, a, mode_a), self._print(self.copy, b, mode_b)
        if left != right:
            self.found.append((pointer, VALUE, left, right))


# --- operations ---------------------------------------------------------------------------------------------------


def _mapping(value: Any, what: str) -> dict[Any, Any]:
    if not isinstance(value, dict):
        raise ContractError(f"has a {what} that is not a mapping")
    return value


def _parameters(document: dict[str, Any], *lists: Any) -> dict[str, Any]:
    """By (`in`, `name`); a later list wins, so an operation's own parameter replaces its path's."""
    found: dict[str, Any] = {}
    for entries in lists:
        if not isinstance(entries, list):
            raise ContractError("has parameters that are not a list")
        for entry in entries:
            _, target = _deref(document, entry)
            if isinstance(target, dict) and "in" in target and "name" in target:
                found[f"{target['in']}:{target['name']}"] = entry
            else:
                found[str(_mapping(entry, "parameter").get("$ref", "?"))] = entry
    return found


def _security(value: Any) -> list[Any]:
    if not isinstance(value, list):
        raise ContractError("has a security list that is not a list")
    entries = [
        {str(name): sorted(map(str, scopes)) if isinstance(scopes, list) else scopes for name, scopes in
         _mapping(entry, "security requirement").items()}
        for entry in value
    ]  # fmt: skip
    return sorted(entries, key=lambda entry: json.dumps(entry, sort_keys=True, default=repr))


def _path_item(document: dict[str, Any], item: dict[Any, Any]) -> dict[Any, Any]:
    """A referenced path item with the keys written beside its `$ref` on top: its operations are never hidden."""
    followed: set[str] = set()
    while (target := _resolve(document, ref := item.get("$ref"))) is not None and ref not in followed:
        followed.add(ref)
        item = {**target, **{key: value for key, value in item.items() if key != "$ref"}}
    return item


def _operations(document: dict[str, Any]) -> dict[tuple[str, str], dict[str, Any]]:
    found: dict[tuple[str, str], dict[str, Any]] = {}
    paths = _mapping(document.get("paths"), "`paths` entry")
    for path in sorted(paths, key=str):
        if str(path).startswith("x-"):
            continue
        item = _path_item(document, _mapping(paths[path], "path"))
        name = str(path).rstrip("/") or "/"
        if "$ref" in item:  # a remote or dangling one: what it holds cannot be seen, so its text is compared
            found["$ref", str(path)] = {"$ref": item["$ref"]}
        for method in METHODS:
            if method not in item:
                continue
            operation = _mapping(item[method], "operation")
            view = {k: v for k, v in operation.items() if k not in ("parameters", "security")}
            parameters = _parameters(document, item.get("parameters", []), operation.get("parameters", []))
            if parameters:
                view["parameters"] = parameters
            security = _security(operation["security"] if "security" in operation else document.get("security", []))
            if security:
                view["security"] = {"any of": security}
            taken = (method.upper(), name) in found  # both `/a` and `/a/`: neither may hide the other
            found[method.upper(), str(path) if taken else name] = view
    return found


def _difference(kind: str, method: str, path: str, pointers: Iterable[tuple[str, str]], content: Any) -> Difference:
    return Difference(kind, method, path, tuple(pointers), _sha(json.dumps(content))[:32])


def compare_openapi(source: dict[str, Any], copy: dict[str, Any]) -> list[Difference]:
    """One entry for each operation that the copy lacks, has in addition or has with another structure."""
    try:
        theirs, mine = _operations(source), _operations(copy)
        found = []
        for method, path in sorted(theirs.keys() | mine.keys(), key=lambda op: (op[1], op[0])):
            key = (method, path)
            if key not in mine:
                found.append(_difference(MISSING, method, path, (), _Fingerprint(source).of(theirs[key], _NODE)))
            elif key not in theirs:
                found.append(_difference(EXTRA, method, path, (), _Fingerprint(copy).of(mine[key], _NODE)))
            else:
                walk = _Walk(source, copy)
                walk.compare(theirs[key], mine[key], _NODE, "")
                if walk.found:
                    content = sorted(walk.found, key=json.dumps)
                    pointers = [(pointer, what) for pointer, what, _, _ in content]
                    found.append(_difference(DIFFERS, method, path, pointers, content))
        return found
    except RecursionError:
        raise ContractError("the files are nested too deeply to compare") from None


def compare_bytes(source: bytes, copy: bytes) -> list[Difference]:
    if source == copy:
        return []
    content = [hashlib.sha256(source).hexdigest(), hashlib.sha256(copy).hexdigest()]
    return [_difference(DIFFERS, "", "", (), content)]
