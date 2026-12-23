"""A shared store repository, an application repository with its own openspec/, and a `remote` URL that git rewrites
to the store's folder (`url.<path>.insteadOf`), so the remote form is tested without a network."""

import os
import subprocess
from pathlib import Path

import pytest

from l4.config.schema import StoreCfg

REMOTE = "git@host.invalid:group/plans.git"
GATES = "## 0. Gates\n\n- [x] 0.1 Review done\n"
WEB = "## 1. Web page\n<!-- l4:component=web-app -->\n\n- [ ] 1.1 Show the plan\n- [ ] 1.2 Save the plan\n"
API = "## 2. Service\n<!-- l4:component=api -->\n\n- [ ] 2.1 Serve the plan\n"
SIGN = "## 3. Sign-off\n\n- [ ] 3.1 Production check\n"
TASKS = "# Tasks\n\n" + "\n".join([GATES, WEB, API, SIGN])


def requirement(title: str, text: str) -> str:
    return (
        f"### Requirement: {title}\nThe system SHALL {text}.\n\n#### Scenario: Named\n"
        "- **WHEN** it runs\n- **THEN** it works\n"
    )


def main_spec(capability: str, title: str, text: str) -> str:
    return (
        f"# {capability}\n\n## Purpose\nThe {capability} capability describes what the tool does for a named user.\n\n"
        f"## Requirements\n\n{requirement(title, text)}"
    )


def delta(operation: str, title: str, text: str) -> str:
    purpose = "## Purpose\nThis capability describes what the tool does for a named user of the system.\n\n"
    return (purpose if operation == "ADDED" else "") + f"## {operation} Requirements\n\n{requirement(title, text)}"


class Repo:
    def __init__(self, path: Path, environ: dict[str, str]) -> None:
        self.path, self.environ = path, environ

    def git(self, *args: str) -> str:
        done = subprocess.run(
            ["git", *args], cwd=self.path, env=self.environ, check=True, capture_output=True, text=True
        )
        return done.stdout.strip()

    def write(self, files: dict[str, str | None]) -> None:
        for name, text in files.items():
            path = self.path / name
            if text is None:
                path.unlink()
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode("utf-8"))

    def commit(self, files: dict[str, str | None] | None = None) -> str:
        self.write(files or {})
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "x")
        return self.git("rev-parse", "HEAD")


class World:
    def __init__(self, tmp: Path) -> None:
        gitconfig = tmp / "gitconfig"
        gitconfig.write_text(
            "[user]\n\tname = T\n\temail = t@example.invalid\n[init]\n\tdefaultBranch = main\n"
            f'[url "{tmp / "store.git"}"]\n\tinsteadOf = {REMOTE}\n'
        )
        (tmp / "home").mkdir()
        self.environ = {
            "PATH": os.environ["PATH"],
            "HOME": str(tmp / "home"),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": str(gitconfig),
            "L4_CACHE": str(tmp / "cache"),
        }
        self.tmp = tmp
        self.store = self._init("store")
        self.store.commit(
            {
                ".openspec-store/store.yaml": "version: 1\nid: team-plans\n",
                "openspec/config.yaml": "schema: spec-driven\n",
            }
        )
        self.app = self._init("app")
        self.app.commit(
            {
                "openspec/config.yaml": "schema: spec-driven\n",
                "openspec/specs/own/spec.md": main_spec("own", "Own", "do its own work"),
            }
        )

    def _init(self, name: str) -> Repo:
        path = self.tmp / name
        path.mkdir()
        repo = Repo(path, self.environ)
        repo.git("init", "-q", "-b", "main")
        return repo

    def publish(self) -> Repo:
        """The bare repository behind the remote URL, at the store's present `main`."""
        bare = self.tmp / "store.git"
        if not bare.exists():
            subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], env=self.environ, check=True)
        self.store.git("push", "-q", "-f", str(bare), "main:main")
        return Repo(bare, self.environ)

    def change(self, name: str = "add-plan", *, tasks: str = TASKS, specs: dict[str, str] | None = None,
               extra: dict[str, str | None] | None = None) -> str:  # fmt: skip
        base = f"openspec/changes/{name}"
        files: dict[str, str | None] = {
            f"{base}/.openspec.yaml": "schema: spec-driven\ncreated: 2026-01-02\n",
            f"{base}/proposal.md": "## Why\nPlans.\n\n## What Changes\n- plans\n",
            f"{base}/design.md": "# Design\n",
            f"{base}/tasks.md": tasks,
        }
        for capability, text in (specs or {"plans": delta("ADDED", "Plans", "keep plans")}).items():
            files[f"{base}/specs/{capability}/spec.md"] = text
        for path, text in (extra or {}).items():
            files[f"{base}/{path}"] = text
        return self.store.commit(files)

    def cfg(self, **changes: str) -> StoreCfg:
        return StoreCfg(**{"id": "team-plans", "remote": REMOTE, "component": "web-app", **changes})


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)
