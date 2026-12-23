"""`spec.openspec.store` (L4-STO-001, L4-STO-002; store-import D2)."""

import pytest
from pydantic import ValidationError

from l4.config.schema import L4Config

STORE = {"id": "team-plans", "remote": "git@host.invalid:group/plans.git", "component": "web-app"}


def load(**changes):
    return L4Config.model_validate({"spec": {"openspec": {"store": {**STORE, **changes}}}}).spec.openspec.store


def test_no_store_is_the_default():
    assert L4Config().spec.openspec.store is None


def test_a_store_has_a_branch_main_unless_it_says_otherwise():
    assert load().ref == "main"
    assert load(ref="release/2").ref == "release/2"


@pytest.mark.parametrize(
    "remote",
    ["git@host.invalid:group/plans.git", "https://host.invalid/group/plans.git", "ssh://git@host.invalid/plans.git"],
)
def test_the_usual_remote_forms_are_accepted(remote):
    assert load(remote=remote).remote == remote


@pytest.mark.parametrize(
    "bad",
    [
        {"remote": "https://user:s3cretvalue@host.invalid/plans.git"},
        {"remote": "https://s3cretvalue@host.invalid/plans.git"},
        {"remote": "ssh://git:s3cretvalue@host.invalid/plans.git"},
        {"remote": "ext::sh -c s3cretvalue"},
        {"remote": "file:///tmp/s3cretvalue"},
        {"remote": "/tmp/s3cretvalue"},
        {"remote": "-s3cretvalue@host.invalid:plans.git"},
        {"remote": "git@-s3cretvalue:plans.git"},
        {"remote": "ssh://-s3cretvalue/plans.git"},
        {"ref": "-s3cretvalue"},
        {"ref": "a..s3cretvalue"},
        {"ref": "s3cretvalue name"},
        {"id": "S3cretvalue Id"},
        {"component": "-s3cretvalue"},
        {"component": "s3cretvalue/.."},
        {"other": 1},
    ],
)
def test_values_that_are_unsafe_for_git_or_for_a_name_are_refused(bad):
    with pytest.raises(ValidationError):
        load(**bad)


def test_the_loader_never_repeats_a_refused_value(tmp_path):
    from l4.config.loader import ConfigSchemaError, load_config

    (tmp_path / ".l4").mkdir()
    (tmp_path / ".l4" / "config.yaml").write_text(
        "version: 1\nspec:\n  openspec:\n    store:\n      id: team-plans\n      component: web-app\n"
        "      remote: https://user:s3cretvalue@host.invalid/plans.git\n"
    )
    with pytest.raises(ConfigSchemaError) as err:
        load_config(tmp_path)
    assert err.value.code == 2 and "s3cretvalue" not in str(err.value)
    assert "spec.openspec.store.remote" in str(err.value) and "credential" in str(err.value)


@pytest.mark.parametrize("missing", ["id", "remote", "component"])
def test_a_store_needs_its_id_remote_and_component(missing):
    with pytest.raises(ValidationError):
        L4Config.model_validate({"spec": {"openspec": {"store": {k: v for k, v in STORE.items() if k != missing}}}})
