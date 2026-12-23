"""SCN-STO-10 against the real pinned OpenSpec at $L4_HOME/npm (L4_LIVE=1): import, tick, validate, archive, return."""

import os

import pytest

from l4.specs.base import Marker
from l4.specs.openspec import OpenSpecCli, OpenSpecProvider

from .test_store_import import configure, modified, take
from .test_store_return import LINK, give_back, merge

pytestmark = pytest.mark.live


def test_scn_sto_10_a_shared_requirement_is_modified(world, capsys):
    mine = {k: world.environ[k] for k in ("L4_CACHE", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM")}
    world.environ.clear()
    world.environ.update({**os.environ, **mine})
    configure(world)
    modified(world)

    assert take(world) == 0, capsys.readouterr().err
    provider = OpenSpecProvider(world.app.path, world.environ)
    (unit,) = provider.list_units()
    for number in ("1.1", "1.2"):
        provider.set_marker(unit, number, Marker.DONE)
    assert provider.validate(unit).valid
    assert provider.archive(unit).specs_updated
    xdg = world.tmp / "cache" / "openspec-xdg"  # no store was registered for OpenSpec (L4-OSP-001)
    assert not [p for p in xdg.rglob("*") if p.is_file()]
    spec = (world.app.path / "openspec/specs/greet/spec.md").read_text()
    assert "greet a named user loudly" in spec
    cli = OpenSpecCli(world.app.path, world.environ)
    reply = cli.run_json("validate", "greet", "--type", "spec", "--strict", "--json")
    assert reply.data["items"][0]["valid"], reply.data

    merge(world)
    capsys.readouterr()
    assert give_back(world, "--store-dir", str(world.store.path)) == 0
    assert f"+- [x] 1.2 Save the plan (evidence: {LINK})" in capsys.readouterr().out
