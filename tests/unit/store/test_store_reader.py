"""The store reader (L4-STO-003; store-import D3): one commit, git only, no checkout, the clone left as it is."""

import hashlib
from pathlib import Path

import pytest

from l4.exitcodes import ExitCode, L4Exit
from l4.store.reader import open_store


def fingerprint(root: Path) -> dict[str, str]:
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob("*") if p.is_file()
    }


def open_local(world, **kwargs):
    return open_store(world.cfg(), world.environ, world.app.path, store_dir=world.store.path, **kwargs)


def test_the_remote_form_reads_the_head_of_the_configured_branch_into_the_cache(world):
    head = world.change()
    world.publish()
    snapshot = open_store(world.cfg(), world.environ, world.app.path)
    assert snapshot.commit == head
    assert snapshot.change_files("add-plan")["proposal.md"].startswith(b"## Why")
    (cache,) = (world.tmp / "cache" / "stores").iterdir()
    assert (cache / "shallow").read_text().split() == [head]  # depth 1


def test_a_later_read_of_the_remote_sees_the_new_head(world):
    world.change()
    world.publish()
    open_store(world.cfg(), world.environ, world.app.path)
    head = world.change("add-other")
    world.publish()
    snapshot = open_store(world.cfg(), world.environ, world.app.path)
    assert snapshot.commit == head and snapshot.changes() == ["add-other", "add-plan"]


def test_scn_sto_06_a_local_clone_with_uncommitted_edits(world):
    head = world.change()
    world.store.write({"openspec/changes/add-plan/proposal.md": "edited, not committed\n"})
    world.store.write({"openspec/changes/add-plan/new.md": "untracked\n"})
    before = fingerprint(world.store.path)
    snapshot = open_local(world)
    assert snapshot.commit == head
    files = snapshot.change_files("add-plan")
    assert files["proposal.md"].startswith(b"## Why") and "new.md" not in files
    assert fingerprint(world.store.path) == before  # files, branches, refs and index


def test_scn_sto_06_the_commit_can_be_named(world):
    first = world.change()
    world.change("add-other")
    snapshot = open_local(world, store_ref=first)
    assert snapshot.commit == first and snapshot.changes() == ["add-plan"]


@pytest.mark.parametrize("ref", ["--upload-pack=x", "-x", "no-such-ref"])
def test_a_bad_local_ref_is_a_usage_error(world, ref):
    with pytest.raises(L4Exit) as err:
        open_local(world, store_ref=ref)
    assert err.value.code == ExitCode.USAGE_ERROR


def test_the_store_id_must_be_the_configured_one(world):
    with pytest.raises(L4Exit, match="other-plans"):
        open_store(world.cfg(id="other-plans"), world.environ, world.app.path, store_dir=world.store.path)


@pytest.mark.parametrize("text", [None, "- a list\n", "id: [1]\n", ": :\n"])
def test_a_repository_that_is_not_that_store_is_refused(world, text):
    world.store.commit({".openspec-store/store.yaml": text})
    with pytest.raises(L4Exit, match="store.yaml"):
        open_local(world)


def test_scn_sto_07_a_symlink_in_the_change(world):
    world.change()
    (world.store.path / "openspec/changes/add-plan/design.md").unlink()
    (world.store.path / "openspec/changes/add-plan/design.md").symlink_to("/etc/hosts")
    world.store.commit()
    with pytest.raises(L4Exit, match="design.md is a symbolic link"):
        open_local(world).change_files("add-plan")


def test_scn_sto_07_a_change_folder_that_is_a_symlink(world):
    world.change()
    (world.store.path / "openspec/changes/linked").symlink_to("add-plan")
    world.store.commit()
    with pytest.raises(L4Exit, match="symbolic link"):
        open_local(world).change_files("linked")


def test_scn_sto_07_a_submodule_in_the_change(world):
    head = world.change()
    world.store.git("update-index", "--add", "--cacheinfo", f"160000,{head},openspec/changes/add-plan/vendor")
    world.store.git("commit", "-qm", "sub")
    with pytest.raises(L4Exit, match="submodule"):
        open_local(world).change_files("add-plan")


def test_a_large_file_and_too_many_files_are_refused(world, monkeypatch):
    world.change()
    snapshot = open_local(world)
    monkeypatch.setattr("l4.store.reader.MAX_FILE_BYTES", 10)
    with pytest.raises(L4Exit, match="larger than"):
        snapshot.change_files("add-plan")
    monkeypatch.undo()
    monkeypatch.setattr("l4.store.reader.MAX_FILES", 2)
    with pytest.raises(L4Exit, match="more than 2 files"):
        snapshot.change_files("add-plan")


def test_a_change_that_is_not_open_says_whether_it_is_archived(world):
    world.store.commit({"openspec/changes/archive/2026-01-02-old-one/proposal.md": "x\n"})
    snapshot = open_local(world)
    assert snapshot.archived("old-one") and not snapshot.archived("one")
    with pytest.raises(L4Exit, match="archived"):
        snapshot.change_files("old-one")
    with pytest.raises(L4Exit, match="has no change"):
        snapshot.change_files("nothing")


@pytest.mark.parametrize("name", ["../x", "-x", "A_b", "archive", "a/b"])
def test_a_bad_change_name_is_a_usage_error(world, name):
    with pytest.raises(L4Exit) as err:
        open_local(world).change_files(name)
    assert err.value.code == ExitCode.USAGE_ERROR


def test_a_remote_that_cannot_be_read_fails_without_a_checkout(world):
    with pytest.raises(L4Exit, match="could not read the store"):
        open_store(world.cfg(ref="nowhere"), world.environ, world.app.path)
