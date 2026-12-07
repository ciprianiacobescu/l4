"""A `cli_major: 2` opencode delegate reads a checkout with no environment file (L4-DLG-030; SCN-DLG-154 to -157):
OpenCode's `read` denials of `*.env` and `*.env.*` do not stop `grep` or `glob`, whose permission resource is the search
pattern, so the files are not there to match. A v1 delegate's tree keeps them. The pass-level proof (a scripted v2
delegate through the real orchestrator) is in `test_v2_delegate.py`, which needs the load check of L4-OCV-014 gone."""

import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from l4.agents.opencode_v2 import mask_env_files
from l4.config.schema import Profile
from l4.delegate import run as run_module
from l4.delegate.reply import HeadTree

CANARY = "ENVCANARY-4f2a9c\n"
SECRET_FILES = (".env", "config/.env.local", "Prod.ENV", "a/b.env.bak", ".ENV.Local", "deep/er/x.Env.PROD")
KEPT = ("notes.md", "src/environment.py", "x.env/keep.txt", ".envrc", "docs/env.txt", "src/.environment", "dotenv")


def fill(root: Path) -> None:
    for path in (*SECRET_FILES, *KEPT):
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(CANARY if path in SECRET_FILES else "keep\n")


# -- the pure function --------------------------------------------------------------------------------


def test_scn_dlg_154_every_environment_file_goes_in_any_case_and_at_any_depth_the_others_stay(tmp_path):
    fill(tmp_path)
    removed = mask_env_files(tmp_path)
    assert sorted(p.relative_to(tmp_path).as_posix() for p in removed) == sorted(SECRET_FILES)
    assert not any((tmp_path / path).exists() for path in SECRET_FILES)
    assert all((tmp_path / path).read_text() == "keep\n" for path in KEPT)
    grep = subprocess.run(["grep", "-r", "ENVCANARY", str(tmp_path)], capture_output=True, text=True, check=False)
    assert grep.returncode == 1 and grep.stdout == ""  # a recursive search for the canary finds nothing


def test_the_root_file_is_removed_unlike_the_instruction_files_the_root_of_which_is_spared(tmp_path):
    (tmp_path / ".env").write_text(CANARY)
    (tmp_path / "AGENTS.md").write_text("root instructions\n")
    from l4.agents.opencode import mask_instruction_files

    mask_instruction_files(tmp_path)
    assert (tmp_path / ".env").exists() and (tmp_path / "AGENTS.md").exists()  # the first mask spares both at the root
    mask_env_files(tmp_path)
    assert not (tmp_path / ".env").exists() and (tmp_path / "AGENTS.md").exists()


def test_scn_dlg_155_a_link_named_like_an_environment_file_is_removed_not_followed(tmp_path):
    outside = tmp_path / "outside"
    (outside / "folder").mkdir(parents=True)
    (outside / "folder" / "keep.txt").write_text("outside\n")
    (outside / "secret").write_text(CANARY)
    tree = tmp_path / "tree"
    (tree / "docs").mkdir(parents=True)
    (tree / "docs" / "prod.env").symlink_to(outside / "secret")
    (tree / "docs" / "shared.env.d").symlink_to(outside / "folder", target_is_directory=True)
    (tree / ".ENV").symlink_to(outside / "folder", target_is_directory=True)
    (tree / "docs" / "dangling.env").symlink_to(tmp_path / "missing")
    (tree / "docs" / "keep.md").write_text("keep\n")
    removed = mask_env_files(tree)
    assert sorted(p.name for p in removed) == [".ENV", "dangling.env", "prod.env", "shared.env.d"]
    assert [p.name for p in (tree / "docs").iterdir()] == ["keep.md"] and not (tree / ".ENV").is_symlink()
    assert (outside / "secret").read_text() == CANARY and (outside / "folder" / "keep.txt").exists()


def test_a_link_to_a_folder_is_not_entered(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "prod.env").write_text(CANARY)
    tree = tmp_path / "tree"
    tree.mkdir()
    (tree / "linked").symlink_to(outside, target_is_directory=True)  # not named like an environment file
    assert mask_env_files(tree) == [] and (outside / "prod.env").read_text() == CANARY


def test_a_directory_named_like_an_environment_file_stays_but_its_files_are_checked(tmp_path):
    (tmp_path / "x.env").mkdir()
    (tmp_path / "x.env" / "keep.txt").write_text("keep\n")
    (tmp_path / "x.env" / ".env").write_text(CANARY)
    removed = mask_env_files(tmp_path)
    assert [p.relative_to(tmp_path).as_posix() for p in removed] == ["x.env/.env"]
    assert (tmp_path / "x.env" / "keep.txt").exists()


def test_git_is_not_entered(tmp_path):
    (tmp_path / ".git" / "hooks").mkdir(parents=True)
    (tmp_path / ".git" / "hooks" / "x.env").write_text("git's own\n")
    (tmp_path / "sub" / ".git").mkdir(parents=True)
    (tmp_path / "sub" / ".git" / ".env").write_text("git's own\n")
    assert mask_env_files(tmp_path) == []
    assert (tmp_path / ".git" / "hooks" / "x.env").exists() and (tmp_path / "sub" / ".git" / ".env").exists()


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any directory")
def test_a_directory_that_cannot_be_read_raises_instead_of_leaving_its_files(tmp_path):
    (tmp_path / "locked").mkdir()
    (tmp_path / "locked" / ".env").write_text(CANARY)
    (tmp_path / "locked").chmod(0o000)
    try:
        with pytest.raises(PermissionError):
            mask_env_files(tmp_path)  # fail closed: a silently skipped directory would keep its `.env`
    finally:
        (tmp_path / "locked").chmod(0o755)


# -- the checkout the pass makes -----------------------------------------------------------------------


@pytest.fixture
def committed(tmp_path, make_repo, raw, git_for):
    repo = make_repo("env")
    fill(repo)
    (repo / "docs").mkdir(exist_ok=True)
    (repo / "docs" / "AGENTS.md").write_text("steer\n")
    raw(repo, "add", "-A")
    raw(repo, "commit", "-q", "-m", "files")
    git = git_for(repo)
    pass_ = SimpleNamespace(
        tree=None,
        masked_tree=None,
        env_masked_tree=None,
        head=git.rev_parse("HEAD"),
        logs=[],
        benches=[],
    )
    pass_.s = SimpleNamespace(git=git)
    pass_.benches = [SimpleNamespace(unit_cache=tmp_path / "cache", restore_ledger=lambda: None)]
    (tmp_path / "cache").mkdir()
    return SimpleNamespace(repo=repo, git=git, pass_=pass_, raw=raw)


def trees_of(git) -> list[str]:
    return [
        line for line in git.run("worktree", "list", "--porcelain").stdout.splitlines() if line.startswith("worktree")
    ]


def test_scn_dlg_154_the_checkout_of_a_v2_delegate_has_no_environment_file_the_git_tree_still_does(committed):
    pass_ = committed.pass_
    tree = run_module._Pass._detached(pass_, masked=True, env_masked=True)
    assert not any((tree / path).exists() for path in SECRET_FILES) and not (tree / "docs" / "AGENTS.md").exists()
    assert all((tree / path).exists() for path in KEPT)  # the instruction mask ran too, and nothing else went
    head = HeadTree.at(committed.git, "HEAD", "")
    assert all(head.read(path) == CANARY for path in SECRET_FILES)  # the claims resolve against the git tree
    assert all((committed.repo / path).read_text() == CANARY for path in SECRET_FILES)  # and the main checkout


def test_scn_dlg_157_the_tree_of_a_v1_delegate_keeps_its_environment_files(committed):
    tree = run_module._Pass._detached(committed.pass_, masked=True)
    assert all((tree / path).exists() for path in SECRET_FILES)  # v1 behaviour is unchanged
    assert not (tree / "docs" / "AGENTS.md").exists()  # the instruction files still go


def test_scn_dlg_157_a_v1_tree_and_a_v2_tree_are_two_trees_and_both_are_removed_at_the_end(committed):
    pass_ = committed.pass_
    v1 = run_module._Pass._detached(pass_, masked=True)
    v2 = run_module._Pass._detached(pass_, masked=True, env_masked=True)
    plain = run_module._Pass._detached(pass_)
    assert len({v1, v2, plain}) == 3
    assert (v1 / ".env").exists() and not (v2 / ".env").exists() and (plain / "docs" / "AGENTS.md").exists()
    assert run_module._Pass._detached(pass_, masked=True, env_masked=True) is v2  # cached: one tree per kind
    run_module._Pass._cleanup(pass_)
    assert not v1.exists() and not v2.exists() and not plain.exists()
    assert len(trees_of(committed.git)) == 1  # only the main checkout is left registered


def test_scn_dlg_156_a_mask_that_fails_leaves_no_tree_and_caches_none(committed, monkeypatch):
    pass_ = committed.pass_

    def broken(root):
        raise PermissionError("cannot remove")

    monkeypatch.setattr(run_module, "mask_env_files", broken)
    with pytest.raises(PermissionError):
        run_module._Pass._detached(pass_, masked=True, env_masked=True)
    assert pass_.env_masked_tree is None and pass_.masked_tree is None and pass_.tree is None
    assert not (pass_.benches[0].unit_cache / "delegate-tree-masked-env").exists()
    assert len(trees_of(committed.git)) == 1  # the half-masked worktree is not left registered either
    monkeypatch.undo()
    again = run_module._Pass._detached(pass_, masked=True, env_masked=True)  # the next call starts clean
    assert not (again / ".env").exists()


def test_the_default_call_reads_only_the_plain_tree_attribute(committed):
    """`test_f12`'s stand-in has `tree` alone: a plain tree never touches the other two."""
    fake = SimpleNamespace(tree=None, head=committed.pass_.head, benches=committed.pass_.benches, s=committed.pass_.s)
    assert (run_module._Pass._detached(fake) / ".env").exists()


# -- which tree a delegate gets -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("profile", "masks"),
    [
        (Profile(adapter="opencode", model="opencode-go/deepseek-v4.1-flash", vendor="deepseek"), (True, False)),
        (
            Profile(
                adapter="opencode", model="opencode-go/deepseek-v4.1-flash", vendor="deepseek", options={"cli_major": 1}
            ),
            (True, False),
        ),
        (
            Profile(
                adapter="opencode", model="opencode-go/deepseek-v4.1-flash", vendor="deepseek", options={"cli_major": 2}
            ),
            (True, True),
        ),
        (Profile(adapter="copilot-cli", model="gpt-6.1-sol", vendor="openai"), (True, False)),
        (Profile(adapter="kiro-cli", model="claude-sonnet-4.5", vendor="anthropic"), (False, False)),
        (Profile(adapter="claude-code", model="claude-sonnet-5", vendor="anthropic"), (False, False)),
        (Profile(adapter="codex", model="gpt-6.1-sol", vendor="openai"), (False, False)),
    ],
)
def test_the_tree_a_delegate_gets_follows_its_cli(profile, masks):
    assert run_module.tree_masks(profile) == masks
