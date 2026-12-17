"""Tests for TRO attributes: transparency claims about the TRO as a whole."""

import datetime
import json

import pytest
from click.testing import CliRunner

from tro_utils import TROAttributeType, TRPAttribute
from tro_utils.cli import cli
from tro_utils.models import (
    TransparentResearchObject,
    TRSCapability,
    TrustedResearchSystem,
)
from tro_utils.tro_utils import TRO

TRS_ID = "https://trs.example.org/"
CODE_CAP = "https://trs.example.org/code-included"
ISOLATION_CAP = "https://trs.example.org/isolation"


def _make_tro():
    """A TRO whose TRS can ensure code is included and isolate the network,
    with one performance claiming isolation."""
    tro = TransparentResearchObject(
        trs=TrustedResearchSystem(
            trs_id=TRS_ID,
            capabilities=[
                TRSCapability(CODE_CAP, "trov:CanEnsureCodeIncludedInTROPackage"),
                TRSCapability(ISOLATION_CAP, "trov:CanProvideInternetIsolation"),
            ],
        )
    )
    utc = datetime.timezone.utc
    tro.add_performance(
        start_time=datetime.datetime(2024, 1, 1, 10, 0, tzinfo=utc),
        end_time=datetime.datetime(2024, 1, 1, 11, 0, tzinfo=utc),
        attrs=[TRPAttribute.NET_ISOLATION],
    )
    return tro


class TestAddAttribute:
    def test_warranted_by_its_capability_by_default(self):
        tro = _make_tro()

        attr = tro.add_attribute(TROAttributeType.CODE_INCLUDED)

        assert attr.attribute_id == "tro/attribute/0"
        assert attr.attribute_type == "trov:CodeIncludedInTROPackage"
        assert attr.warranted_by_ids == [CODE_CAP]
        assert tro.to_jsonld()["@graph"][0]["trov:hasAttribute"] == [
            {
                "@id": "tro/attribute/0",
                "@type": "trov:CodeIncludedInTROPackage",
                "trov:warrantedBy": {"@id": CODE_CAP},
            }
        ]

    def test_identifies_all_input_data_by_performance_attributes(self):
        tro = _make_tro()

        attr = tro.add_attribute(
            "trov:IdentifiesAllInputData", warranted_by="trp/0/attribute/0"
        )

        assert attr.warranted_by_ids == ["trp/0/attribute/0"]

    def test_identifies_all_input_data_needs_a_warrant(self):
        with pytest.raises(ValueError, match="trp/0/attribute/0"):
            _make_tro().add_attribute(TROAttributeType.IDENTIFIES_ALL_INPUT)

    def test_identifies_all_input_data_not_by_a_capability(self):
        with pytest.raises(ValueError, match="not by the capability"):
            _make_tro().add_attribute(
                TROAttributeType.IDENTIFIES_ALL_INPUT, warranted_by=[ISOLATION_CAP]
            )

    def test_several_warrants(self):
        tro = _make_tro()

        attr = tro.add_attribute(
            TROAttributeType.CODE_INCLUDED,
            warranted_by=[CODE_CAP, "trp/0/attribute/0"],
        )

        assert attr.warranted_by_ids == [CODE_CAP, "trp/0/attribute/0"]
        warrants = tro.to_jsonld()["@graph"][0]["trov:hasAttribute"][0][
            "trov:warrantedBy"
        ]
        assert warrants == [{"@id": CODE_CAP}, {"@id": "trp/0/attribute/0"}]

    def test_missing_capability(self):
        with pytest.raises(ValueError, match="CanExcludeInputs"):
            _make_tro().add_attribute(TROAttributeType.EXCLUDE_INPUT)

    def test_capability_of_another_type(self):
        with pytest.raises(ValueError, match="is not a 'trov:CanEnsureCode"):
            _make_tro().add_attribute(
                TROAttributeType.CODE_INCLUDED, warranted_by=ISOLATION_CAP
            )

    def test_unresolved_warrant(self):
        with pytest.raises(ValueError, match="neither a capability"):
            _make_tro().add_attribute(
                TROAttributeType.CODE_INCLUDED, warranted_by="trp/9/attribute/0"
            )

    def test_empty_warrants(self):
        with pytest.raises(ValueError, match="at least one warrant"):
            _make_tro().add_attribute(TROAttributeType.CODE_INCLUDED, warranted_by=[])

    @pytest.mark.parametrize(
        "attr", [TRPAttribute.NET_ISOLATION, "trov:InternetIsolation", "ex:Claim"]
    )
    def test_not_a_tro_attribute_type(self, attr):
        tro = _make_tro()
        with pytest.raises(ValueError, match="not a TRO attribute type"):
            tro.add_attribute(attr)
        assert tro.attributes == []

    def test_capability_typed_several_ways(self):
        tro = _make_tro()
        tro.trs.capabilities[0].capability_type = [
            "trov:CanEnsureCodeIncludedInTROPackage",
            "ex:CodeArchiving",
        ]

        attr = tro.add_attribute(TROAttributeType.CODE_INCLUDED)

        assert attr.warranted_by_ids == [CODE_CAP]

    def test_roundtrip(self, tmp_path):
        tro = _make_tro()
        tro.add_attribute(TROAttributeType.CODE_INCLUDED)
        tro.add_attribute(
            TROAttributeType.IDENTIFIES_ALL_INPUT, warranted_by=["trp/0/attribute/0"]
        )
        tro.save(tmp_path / "tro.jsonld")

        loaded = TransparentResearchObject.load(tmp_path / "tro.jsonld")

        assert loaded.attributes == tro.attributes
        assert loaded.attributes[1].attribute_id == "tro/attribute/1"


@pytest.fixture
def declaration(tmp_path):
    """A declaration whose TRS can ensure code is included, with one
    arrangement."""
    workspace = tmp_path / "w"
    workspace.mkdir()
    (workspace / "main.py").write_text("print(1)")
    profile = tmp_path / "trs.jsonld"
    profile.write_text(
        json.dumps(
            {
                "@id": TRS_ID,
                "trov:hasCapability": [
                    {
                        "@id": CODE_CAP,
                        "@type": "trov:CanEnsureCodeIncludedInTROPackage",
                    }
                ],
            }
        )
    )
    tro_file = tmp_path / "tro.jsonld"
    tro = TRO(filepath=str(tro_file), profile=str(profile))
    tro.add_arrangement(str(workspace), comment="snap")
    tro.save()
    return tro_file


class TestAttributeCommands:
    def _run(self, declaration, *args):
        return CliRunner().invoke(cli, ["--declaration", str(declaration), *args])

    def test_add_and_list(self, declaration):
        result = self._run(
            declaration, "attribute", "add", "trov:CodeIncludedInTROPackage"
        )
        assert result.exit_code == 0, result.output

        data = json.loads(declaration.read_text())
        assert data["@graph"][0]["trov:hasAttribute"][0]["trov:warrantedBy"] == {
            "@id": CODE_CAP
        }

        result = self._run(declaration, "attribute", "list")
        assert result.exit_code == 0, result.output
        assert result.output == (
            "Attribute(id=tro/attribute/0): trov:CodeIncludedInTROPackage "
            f"(warranted by {CODE_CAP})\n"
        )

    def test_add_with_warrants(self, declaration):
        result = self._run(
            declaration,
            "attribute",
            "add",
            "trov:CodeIncludedInTROPackage",
            "-w",
            CODE_CAP,
        )
        assert result.exit_code == 0, result.output

    def test_add_without_capability_is_an_error(self, declaration):
        before = declaration.read_text()

        result = self._run(declaration, "attribute", "add", "trov:InputsExcluded")

        assert result.exit_code == 1
        assert "CanExcludeInputs" in result.output
        assert declaration.read_text() == before

    def test_add_rejects_performance_attribute_type(self, declaration):
        result = self._run(declaration, "attribute", "add", "trov:InternetIsolation")
        assert result.exit_code == 2

    def test_report_lists_attributes(self, declaration, tmp_path):
        tro = TRO(filepath=str(declaration))
        tro.add_attribute(TROAttributeType.CODE_INCLUDED)
        tro.save()

        import pathlib

        import tro_utils

        template = pathlib.Path(tro_utils.__file__).parent / "default.jinja2"
        report = tmp_path / "report.md"
        TRO(filepath=str(declaration)).generate_report(str(template), str(report))

        text = report.read_text()
        assert "## TRO Attributes" in text
        assert f"| trov:CodeIncludedInTROPackage | {CODE_CAP} |" in text

    def test_report_without_attributes_has_no_section(self, declaration, tmp_path):
        import pathlib

        import tro_utils

        template = pathlib.Path(tro_utils.__file__).parent / "default.jinja2"
        report = tmp_path / "report.md"
        TRO(filepath=str(declaration)).generate_report(str(template), str(report))

        assert "## TRO Attributes" not in report.read_text()
