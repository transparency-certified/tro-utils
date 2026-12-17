"""New arrangements, performances and TRO attributes never reuse a taken @id.

A loaded declaration's ids need not run from 0 to n-1, and in RDF two nodes
with one @id are one node.
"""

import datetime

import pytest

from tro_utils.models import (
    ArtifactArrangement,
    ArtifactComposition,
    TransparentResearchObject,
)

UTC = datetime.timezone.utc
START = datetime.datetime(2024, 1, 1, 10, 0, tzinfo=UTC)
END = datetime.datetime(2024, 1, 1, 11, 0, tzinfo=UTC)


@pytest.fixture
def workspace(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "a.txt").write_text("a")
    return ws


def _reloaded(tro):
    return TransparentResearchObject.from_jsonld(tro.to_jsonld())


class TestArrangementIds:
    def test_skips_a_taken_id(self, workspace):
        tro = TransparentResearchObject()
        tro.add_arrangement(workspace)
        tro.add_arrangement(workspace)
        # A declaration that once dropped arrangement/0.
        del tro.arrangements[0]
        tro = _reloaded(tro)

        new = tro.add_arrangement(workspace)

        assert new.arrangement_id == "arrangement/2"
        ids = [arr.arrangement_id for arr in tro.arrangements]
        assert len(ids) == len(set(ids))

    def test_snapshot_skips_a_taken_id(self, tmp_path, workspace):
        comp = ArtifactComposition()
        snap = ArtifactArrangement.from_directory(workspace, comp, "arrangement/0")
        snap.save_snapshot(tmp_path / "snap.jsonld", comp)
        tro = TransparentResearchObject()
        tro.add_arrangement(workspace)
        tro.add_arrangement(workspace)
        del tro.arrangements[0]
        tro = _reloaded(tro)

        new = tro.add_arrangement_from_snapshot(tmp_path / "snap.jsonld")

        assert new.arrangement_id == "arrangement/2"

    def test_ids_without_gaps_unchanged(self, workspace):
        tro = TransparentResearchObject()

        ids = [tro.add_arrangement(workspace).arrangement_id for _ in range(3)]

        assert ids == ["arrangement/0", "arrangement/1", "arrangement/2"]


class TestPerformanceIds:
    def test_skips_a_taken_id(self):
        tro = TransparentResearchObject()
        tro.add_performance(START, END)
        tro.add_performance(START, END)
        del tro.performances[0]
        tro = _reloaded(tro)

        new = tro.add_performance(START, END)

        assert new.performance_id == "trp/2"
        # Its bindings and attributes are named under it, so they are new too.
        ids = [perf.performance_id for perf in tro.performances]
        assert len(ids) == len(set(ids))

    def test_ids_without_gaps_unchanged(self):
        tro = TransparentResearchObject()

        ids = [tro.add_performance(START, END).performance_id for _ in range(3)]

        assert ids == ["trp/0", "trp/1", "trp/2"]
