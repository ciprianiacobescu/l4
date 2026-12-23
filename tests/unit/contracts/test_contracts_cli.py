"""`l4 contracts check` and `accept` against local git repositories (L4-CTR-003, L4-CTR-004; D2, D4, D5)."""

import json
import os
from collections.abc import Callable
from pathlib import Path

import pytest
import yaml

from l4.cli import main
from l4.contracts import source as source_module
from l4.contracts.source import SourceError, fetch_source, read_source_dir
from l4.security.protected import is_protected

REMOTE = "git@git.example.invalid:acme/scheduler.git"
TOKEN = "ghp_" + "a1B2c3D4" * 5


def openapi(*paths: str, note: str = "string", words: str = "w") -> str:
    operations = {
        path: {
            "post": {
                "description": words,
                "requestBody": {"content": {"application/json": {"schema": {"type": note}}}},
                "responses": {},
            }
        }
        for path in paths
    }
    return yaml.safe_dump({"openapi": "3.0.3", "paths": operations})


class World:
    """A source repository, a repository with a copy of its file, and the person or agent that runs `l4`."""

    def __init__(self, tmp_path: Path, raw: Callable[..., str], environ: dict[str, str]) -> None:
        self.raw = raw
        self.source = tmp_path / "source"
        self.repo = tmp_path / "repo"
        for path in (self.source, self.repo):
            path.mkdir()
            raw(path, "init", "-q")
        gitconfig = tmp_path / "gitconfig"
        gitconfig.write_text(
            Path(environ["GIT_CONFIG_GLOBAL"]).read_text() + f'\n[url "file://{self.source}"]\n\tinsteadOf = {REMOTE}\n'
        )
        self.environ = {**environ, "GIT_CONFIG_GLOBAL": str(gitconfig), "L4_CACHE": str(tmp_path / "cache")}
        self.publish(openapi("/a"))
        self.write("fixtures/api.yaml", openapi("/a"))
        self.configure()
        self.commit()

    def publish(self, text: str | bytes, path: str = "api/openapi.yaml") -> None:
        target = self.source / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode() if isinstance(text, str) else text)
        self.raw(self.source, "add", "-A")
        self.raw(self.source, "commit", "-q", "--allow-empty", "-m", "change")

    def write(self, path: str, text: str) -> None:
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)

    def commit(self) -> None:
        self.raw(self.repo, "add", "-A")
        self.raw(self.repo, "commit", "-q", "--allow-empty", "-m", "work")

    def entry(self, ident: str = "api", **changes: object) -> dict:
        source = {"remote": REMOTE, "ref": "main", "path": "api/openapi.yaml"}
        return {"id": ident, "copy": "fixtures/api.yaml", "format": "openapi", "source": source, **changes}

    def configure(self, *entries: dict) -> None:
        contracts = list(entries) or [self.entry()]
        self.write(".l4/config.yaml", yaml.safe_dump({"version": 1, "contracts": contracts}))

    def l4(self, *args: str) -> int:
        return main(["contracts", *args, "--repo", str(self.repo)], environ=self.environ)

    @property
    def accepted(self) -> Path:
        return self.repo / ".l4" / "contracts" / "api.json"

    def tree(self) -> dict[str, bytes]:
        return {
            str(p.relative_to(self.repo)): p.read_bytes()
            for p in self.repo.rglob("*")
            if p.is_file() and ".git" not in p.relative_to(self.repo).parts
        }


@pytest.fixture
def world(tmp_path: Path, raw, git_environ, monkeypatch: pytest.MonkeyPatch) -> World:
    monkeypatch.setattr("l4.actor._stdin_tty", lambda: True)
    return World(tmp_path, raw, git_environ)


def test_scn_ctr_01_no_contracts(world: World, capsys, monkeypatch: pytest.MonkeyPatch) -> None:
    world.write(".l4/config.yaml", "version: 1\n")
    monkeypatch.setattr(source_module, "fetch_source", lambda *a, **k: pytest.fail("a source was read"))
    assert world.l4("check") == 0
    assert "no contracts are configured" in capsys.readouterr().out
    assert world.l4("check", "--json") == 0
    assert json.loads(capsys.readouterr().out)["contracts"] == []


def test_scn_ctr_02_the_command_refuses_an_unsafe_entry(world: World, capsys) -> None:
    bad = f"https://oauth2:{TOKEN}@git.example.invalid/acme/scheduler.git"
    world.configure(world.entry(source={"remote": bad, "ref": "main", "path": "api/openapi.yaml"}))
    assert world.l4("check") == 2
    said = capsys.readouterr()
    assert "contracts[0].source.remote" in said.err
    assert TOKEN not in said.out + said.err


def test_an_equal_copy_exits_0_and_names_both_commits(world: World, capsys, raw) -> None:
    assert world.l4("check") == 0
    out = capsys.readouterr().out
    assert raw(world.source, "rev-parse", "HEAD")[:12] in out and raw(world.repo, "rev-parse", "HEAD")[:12] in out
    assert "main@" in out and "0 new, 0 accepted, 0 settled" in out and "uncommitted" not in out
    world.write("fixtures/api.yaml", openapi("/a", words="edited"))
    assert world.l4("check") == 0
    assert "uncommitted" in capsys.readouterr().out


def test_scn_ctr_03_a_new_operation_is_reported(world: World, capsys) -> None:
    world.publish(openapi("/a", "/b"))
    assert world.l4("check") == 11
    out = capsys.readouterr().out
    assert "1 new" in out and "missing_in_copy POST /b" in out


def test_scn_ctr_07_accept_then_check(world: World, capsys) -> None:
    world.publish(openapi("/a", "/b", note="integer"))
    assert world.l4("accept", "api", "--reason", "the copy stays behind") == 0
    saved = json.loads(world.accepted.read_text())
    assert saved["reason"] == "the copy stays behind" and len(saved["source_commit"]) == 40 and saved["date"]
    assert [(e["kind"], e["method"], e["path"]) for e in saved["accepted"]] == [
        ("differs", "POST", "/a"),
        ("missing_in_copy", "POST", "/b"),
    ]
    capsys.readouterr()
    assert world.l4("check") == 0
    assert "0 new, 2 accepted, 0 settled" in capsys.readouterr().out
    world.publish(openapi("/a", "/b", note="integer", words="only wording"))
    assert world.l4("check") == 0


def test_agents_may_not_edit_the_accepted_file() -> None:
    assert is_protected(".l4/contracts/api.json")


def test_scn_ctr_08_an_accepted_operation_changes_again(world: World, capsys) -> None:
    world.publish(openapi("/a", note="integer"))
    assert world.l4("accept", "api", "--reason", "known") == 0
    world.publish(openapi("/a", note="boolean"))  # the same pointer, another value
    capsys.readouterr()
    assert world.l4("check") == 11
    assert "1 new, 0 accepted, 1 settled" in capsys.readouterr().out


def test_a_difference_that_went_away_is_settled_and_no_failure(world: World, capsys) -> None:
    world.publish(openapi("/a", "/b"))
    assert world.l4("accept", "api", "--reason", "known") == 0
    world.write("fixtures/api.yaml", openapi("/a", "/b"))
    capsys.readouterr()
    assert world.l4("check") == 0
    assert "0 new, 0 accepted, 1 settled" in capsys.readouterr().out


@pytest.mark.parametrize("marker", ["CLAUDECODE", "AI_AGENT", None])
def test_scn_ctr_09_an_agent_does_not_accept(world: World, capsys, monkeypatch, marker: str | None) -> None:
    world.publish(openapi("/a", "/b"))
    if marker is None:
        monkeypatch.setattr("l4.actor._stdin_tty", lambda: False)
    else:
        world.environ[marker] = "1"
    before = world.tree()
    assert world.l4("accept", "api", "--reason", "go") == 2
    assert world.tree() == before and not world.accepted.exists()
    assert "person" in capsys.readouterr().err


def test_accept_needs_a_reason_and_a_known_contract(world: World) -> None:
    assert world.l4("accept", "api") == 2
    assert world.l4("accept", "api", "--reason", "  ") == 2
    assert world.l4("accept", "other", "--reason", "go") == 2
    assert not world.accepted.exists()


def _break(world: World, how: str) -> None:
    limit = source_module.MAX_CONTRACT_BYTES
    if how == "fetch":
        world.environ["GIT_CONFIG_GLOBAL"] = os.devnull
        world.environ["GIT_SSH_COMMAND"] = "false"
    elif how == "branch":
        source = {"remote": REMOTE, "ref": "gone", "path": "api/openapi.yaml"}
        world.configure(world.entry(source=source))
    elif how == "source missing":
        world.raw(world.source, "rm", "-q", "api/openapi.yaml")
        world.raw(world.source, "commit", "-q", "-m", "gone")
    elif how == "source does not parse":
        world.publish("a: [")
    elif how == "source is not OpenAPI":
        world.publish("hello: 1")
    elif how == "source too large":
        world.publish(openapi("/a") + "#" * limit)
    elif how == "source is a link":
        target = world.source / "api" / "openapi.yaml"
        target.unlink()
        target.symlink_to("other.yaml")
        world.raw(world.source, "add", "-A")
        world.raw(world.source, "commit", "-q", "-m", "link")
    elif how == "copy missing":
        (world.repo / "fixtures" / "api.yaml").unlink()
    elif how == "copy does not parse":
        world.write("fixtures/api.yaml", "a: [")
    elif how == "copy too large":
        world.write("fixtures/api.yaml", openapi("/a") + "#" * limit)
    elif how == "copy is a link":
        copy = world.repo / "fixtures" / "api.yaml"
        copy.rename(copy.with_name("real.yaml"))
        copy.symlink_to("real.yaml")
    elif how == "accepted file is broken":
        world.write(".l4/contracts/api.json", "{")


@pytest.mark.parametrize(
    "how",
    [
        "fetch",
        "branch",
        "source missing",
        "source does not parse",
        "source is not OpenAPI",
        "source too large",
        "source is a link",
        "copy missing",
        "copy does not parse",
        "copy too large",
        "copy is a link",
        "accepted file is broken",
    ],
)
def test_scn_ctr_10_the_source_or_the_copy_cannot_be_read(world: World, capsys, how: str) -> None:
    _break(world, how)
    before = world.tree()
    assert world.l4("check") == 3
    out = capsys.readouterr().out
    assert "api: not checked" in out and "0 new" not in out
    if how != "accepted file is broken":
        assert world.l4("accept", "api", "--reason", "go") == 3
        assert world.tree() == before


def test_an_unreadable_contract_outranks_new_differences(world: World, capsys) -> None:
    world.publish(openapi("/a", "/b"))
    world.configure(world.entry(), world.entry("broken", copy="fixtures/none.yaml"))
    assert world.l4("check") == 3
    out = capsys.readouterr().out
    assert "missing_in_copy POST /b" in out and "broken: not checked" in out


def test_scn_ctr_11_the_copy_is_left_alone(world: World, raw) -> None:
    world.publish(openapi("/a", "/b", note="integer"))
    before = world.tree()
    status = raw(world.repo, "status", "--porcelain", "--ignored")
    assert world.l4("check") == 11
    assert world.tree() == before and raw(world.repo, "status", "--porcelain", "--ignored") == status


def test_the_bytes_format(world: World, capsys) -> None:
    world.configure(world.entry(format="bytes"))
    assert world.l4("check") == 0
    world.write("fixtures/api.yaml", openapi("/a") + "# more\n")
    capsys.readouterr()
    assert world.l4("check") == 11
    assert "the files differ" in capsys.readouterr().out
    assert world.l4("accept", "api", "--reason", "go") == 0
    assert world.l4("check") == 0


def test_json_prints_everything(world: World, capsys) -> None:
    paths = [f"/p{i:03d}" for i in range(60)]
    world.publish(openapi("/a", *paths))
    assert world.l4("check") == 11
    out = capsys.readouterr().out
    assert out.count("missing_in_copy") == 50 and "10 more" in out
    assert world.l4("check", "--json") == 11
    [block] = json.loads(capsys.readouterr().out)["contracts"]
    assert len(block["new"]) == 60 and block["id"] == "api" and len(block["source"]["commit"]) == 40


def test_a_line_shows_at_most_three_pointers(world: World, capsys) -> None:
    def fields(*names: str) -> str:
        document = yaml.safe_load(openapi("/a"))
        document["paths"]["/a"]["post"]["requestBody"] = {name: 1 for name in names}
        return yaml.safe_dump(document)

    world.publish(fields("f1", "f2", "f3", "f4", "f5"))
    assert world.l4("check") == 11
    line = next(line for line in capsys.readouterr().out.splitlines() if "differs" in line)
    assert "/requestBody/f2" in line and "/requestBody/f3" not in line and "+3 more" in line  # `content` and f1-f5


def test_text_from_the_files_is_made_safe(world: World, capsys) -> None:
    world.publish(openapi("/a", f"/x\x1b[31m\n{TOKEN}", "/" + "y" * 5000))
    assert world.l4("check") == 11
    out = capsys.readouterr().out
    assert "\x1b" not in out and TOKEN not in out and max(map(len, out.splitlines())) < 600
    assert world.l4("check", "--json") == 11
    assert TOKEN not in capsys.readouterr().out


def test_source_dir_reads_the_clone_without_a_fetch(world: World, capsys, raw, tmp_path: Path) -> None:
    clone = tmp_path / "clone"
    raw(tmp_path, "clone", "-q", str(world.source), str(clone))
    world.publish(openapi("/a", "/b"))  # the clone has not fetched this
    (clone / "api" / "openapi.yaml").write_text(openapi("/a", "/local"))
    raw(clone, "commit", "-q", "-am", "a local commit that origin does not have")
    assert world.l4("check", "--source-dir", f"api={clone}") == 0
    raw(clone, "fetch", "-q", "origin")
    capsys.readouterr()
    assert world.l4("check", "--source-dir", f"api={clone}") == 11
    assert "POST /b" in capsys.readouterr().out
    assert world.l4("accept", "api", "--reason", "go", "--source-dir", f"api={clone}") == 0


def test_source_dir_is_checked(world: World, tmp_path: Path, capsys) -> None:
    assert world.l4("check", "--source-dir", f"other={tmp_path}") == 2
    assert world.l4("check", "--source-dir", "api") == 2
    assert world.l4("check", "--source-dir", f"api={tmp_path / 'none'}") == 3
    assert "api: not checked" in capsys.readouterr().out


def test_fetch_takes_one_commit_of_the_branch(world: World, raw, tmp_path: Path) -> None:
    world.publish(openapi("/a", "/b"))
    raw(world.source, "tag", "v1")
    got = fetch_source(f"file://{world.source}", "main", "api/openapi.yaml", tmp_path / "c", environ=world.environ)
    assert got.commit == raw(world.source, "rev-parse", "HEAD").strip()
    assert got.data == (world.source / "api" / "openapi.yaml").read_bytes()
    assert not list((tmp_path / "c" / "contracts").iterdir())  # the bare repository is gone
    with pytest.raises(SourceError):
        fetch_source(f"file://{world.source}", "v1", "api/openapi.yaml", tmp_path / "c", environ=world.environ)
    with pytest.raises(SourceError):
        read_source_dir(world.repo, "main", "api/openapi.yaml", environ=world.environ)


@pytest.mark.parametrize(
    ("set_by_caller", "expected"),
    [({}, "ssh -o BatchMode=yes"), ({"GIT_SSH_COMMAND": "ssh -i key"}, "ssh -i key -o BatchMode=yes")],
)
def test_the_fetch_never_prompts(world: World, set_by_caller: dict, expected: str) -> None:
    environ = source_module.quiet_environ({**world.environ, **set_by_caller}, world.repo)
    assert environ["GIT_SSH_COMMAND"] == expected and environ["GCM_INTERACTIVE"] == "never"
