"""Record the OpenSpec CLI replies that the unit tests replay, into `tests/fixtures/recorded/openspec/<version>/`.

    uv run --frozen python scripts/dev/record_openspec.py --l4-home <L4_HOME with that version at npm/>

The version is what the installed CLI reports. Each case runs in a small repository built here, with a scratch HOME and
XDG folders; the repository path in a reply is written as `{{REPO}}` (`{{ANCESTOR}}`: the folder above it)."""

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tests.unit.specs.conftest import FAREWELL_DELTA, FAREWELL_TASKS, GRAMMAR_LINES, GREETING_DELTA  # noqa: E402

from l4.config.defaults import openspec_entrypoint, openspec_env, resolve_executable  # noqa: E402
from l4.proc import run_process  # noqa: E402

PURPOSE = "Greeting a named user of the command line tool, with the exact output format."
SCENARIO = (
    "#### Scenario: Named greeting\n- **WHEN** the user runs `greet Ada`\n- **THEN** the output is `Hello, Ada!`\n"
)
LONG = "The system SHALL greet the user. " + "It keeps the exact output format of the greeting. " * 10
SENTENCE = (  # a requirement named like the warning about long requirements
    "Requirement text is very long (>500 characters). Move examples and edge cases into scenarios, "
    "or split it into separate requirements that each state one behavior."
)


def requirement(name: str, text: str, scenario: str = SCENARIO) -> str:
    return f"### Requirement: {name}\n{text}\n\n{scenario}"


def added(*blocks: str) -> str:
    return f"## Purpose\n{PURPOSE}\n\n## ADDED Requirements\n\n" + "\n".join(blocks)


def main_spec(*blocks: str) -> str:
    return f"# greeting Specification\n\n## Purpose\n{PURPOSE}\n\n## Requirements\n\n" + "\n".join(blocks)


GREETING = main_spec(requirement("Greet by name", "The system SHALL greet the user by the given name."))


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def change(repo: Path, name: str, specs: dict[str, str], tasks: str = "## 1. Do\n\n- [x] 1.1 done\n") -> None:
    folder = repo / "openspec" / "changes" / name
    write(folder / ".openspec.yaml", "schema: spec-driven\ncreated: 2026-10-03\n")
    write(folder / "proposal.md", f"# Proposal\n\n## Why\n{PURPOSE}\n\n## What Changes\n- {name}\n")
    write(folder / "tasks.md", tasks)
    for capability, text in specs.items():
        write(folder / "specs" / capability / "spec.md", text)


class Recorder:
    def __init__(self, l4_home: Path, scratch: Path) -> None:
        self.scratch = scratch.resolve()
        environ = {
            "PATH": os.environ["PATH"], "HOME": str(self.scratch / "home"), "L4_HOME": str(l4_home.resolve()),
            "L4_CACHE": str(self.scratch / "cache"),
        }  # fmt: skip
        node = resolve_executable("node", environ)
        entry = openspec_entrypoint(environ)
        if node is None or not entry.is_file():
            sys.exit(f"node or {entry} is missing")
        self.command = [node, str(entry)]
        self.env = openspec_env(environ)
        done = run_process([*self.command, "--version"], self.scratch, self.env, 60.0)
        if done.returncode != 0:
            sys.exit(done.stderr)
        self.version = done.stdout.strip()
        self.out = ROOT / "tests" / "fixtures" / "recorded" / "openspec" / self.version
        if self.out.exists():  # the recordings of 1.14.0 have cases this script does not make
            sys.exit(f"{self.out} exists: move it away to record {self.version} again")
        self.out.mkdir(parents=True)
        self.index: list[str] = []

    def repo(self, name: str) -> Path:
        repo = self.scratch / name
        (repo / "openspec" / "changes").mkdir(parents=True)
        return repo

    def record(
        self, case: str, repo: Path, *args: str, indexed: bool = True, root: str = "{{REPO}}", suffix: str = "json"
    ) -> None:
        done = run_process([*self.command, *args], repo, self.env, 60.0)
        stdout = done.stdout.replace(str(repo if root == "{{REPO}}" else repo.parent), root)
        if str(self.scratch) in stdout:
            sys.exit(f"{case}: a scratch path is left in the reply:\n{stdout}")
        if suffix == "json":
            json.loads(stdout)
        name = f"{case}.{suffix}"
        (self.out / name).write_text(stdout, encoding="utf-8")
        if indexed:
            row = {"case": case, "argv": ["openspec", *args], "exit": done.returncode, "stdout_file": name}
            self.index.append(json.dumps(row))
        print(f"{self.version} {case}: exit {done.returncode}")

    def validate(self, case: str, repo: Path, item: str, *, strict: bool = True) -> None:
        self.record(case, repo, "validate", item, *(["--strict"] if strict else []), "--json")


def cases(r: Recorder) -> None:
    repo = r.repo("repo")
    write(repo / "openspec" / "specs" / "greeting" / "spec.md", GREETING)
    change(repo, "add-farewell", {"greeting": GREETING_DELTA, "farewell": FAREWELL_DELTA}, FAREWELL_TASKS)
    r.validate("validate-add-farewell-strict", repo, "add-farewell")
    r.record("show-add-farewell", repo, "show", "add-farewell", "--json")
    r.record("validate-noarg", repo, "validate", "--strict", "--json", suffix="txt")
    r.validate("validate-unknown", repo, "nope")

    klingon = f"## MODIFIED Requirements\n\n{requirement('Greet in Klingon', 'The system SHALL greet in Klingon.')}"
    change(repo, "modify-missing", {"greeting": klingon})
    r.validate("validate-modify-missing-strict", repo, "modify-missing")
    heading = "### Requirement: Broken scenario heading\nThe system SHALL break.\n\n### Scenario: Three hashtags\n"
    change(repo, "broken-change", {"badcap": f"## ADDED Requirements\n\n{heading}"})
    r.validate("validate-broken-change-strict", repo, "broken-change")
    change(repo, "no-shall", {"banner": added(requirement("Banner line", "A banner line is printed."))})
    r.validate("validate-no-shall-strict", repo, "no-shall")
    r.validate("validate-no-shall-nonstrict", repo, "no-shall", strict=False)

    for name, data in (("task-grammar", "\n"), ("task-grammar-crlf", "\r\n")):
        change(repo, name, {})
        (repo / "openspec" / "changes" / name / "tasks.md").write_bytes(data.join(GRAMMAR_LINES).encode("utf-8"))
        case = name.replace("task-grammar", "apply-task-grammar")
        r.record(case, repo, "instructions", "apply", "--change", name, "--json")

    extras = {"extras": added(requirement("Extra greeting", "The system SHALL greet twice."))}
    change(repo, "with-extras", extras)
    r.validate("validate-with-extras-strict", repo, "with-extras")
    r.record("archive-with-extras-yes-json", repo, "archive", "with-extras", "--yes", "--json")
    change(repo, "with-extras", {"other": extras["extras"]})  # the archive folder of today is taken now
    r.record("archive-target-exists-yes-json", repo, "archive", "with-extras", "--yes", "--json")

    # The length warning (L4-OSP-010): alone, beside another warning, and quoted by a requirement name.
    modified = f"\n## MODIFIED Requirements\n\n{requirement('Greet by name', LONG)}"
    change(repo, "long-delta", {"greeting": added(requirement('Say "hi" aloud', LONG)) + modified})
    r.validate("validate-long-delta-strict", repo, "long-delta")
    r.validate("validate-long-delta-nonstrict", repo, "long-delta", strict=False)
    write(repo / "openspec" / "specs" / "wordy" / "spec.md", main_spec(requirement("Greet at length", LONG)))
    r.validate("validate-long-spec-strict", repo, "wordy")
    no_then = "#### Scenario: Silent\n- **WHEN** the user runs `greet`\n"
    change(repo, "long-no-then", {"hello": added(requirement("Greet", LONG, no_then))})
    r.validate("validate-long-no-then-strict", repo, "long-no-then")
    change(repo, "long-name", {"hello": added(requirement(SENTENCE, "A greeting is printed."))})
    r.validate("validate-long-name-strict", repo, "long-name")

    # A repository without `openspec/` below another OpenSpec root (SCN-DET-08).
    parent = r.repo("parent")
    change(parent, "shared-change", {"greeting": added(requirement("Greet", "The system SHALL greet."))})
    child = parent / "child"
    child.mkdir()
    args = ("validate", "shared-change", "--strict", "--json")
    r.record("root-ancestor", child, *args, indexed=False, root="{{ANCESTOR}}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--l4-home", required=True, type=Path)
    with tempfile.TemporaryDirectory() as scratch:
        recorder = Recorder(parser.parse_args().l4_home, Path(scratch))
        cases(recorder)
        (recorder.out / "_index.jsonl").write_text("\n".join(recorder.index) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
