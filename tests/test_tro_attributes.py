"""Tests for TRO attributes: transparency claims about the TRO as a whole."""

import datetime
import json

import pytest
from click.testing import CliRunner

from tro_utils import TROAttributeType, TRPAttribute
from tro_utils.cli import cli
from tro_utils.models import (
    CustomTerm,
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
        utc = datetime.timezone.utc
        tro.add_performance(
            start_time=datetime.datetime(2024, 1, 1, 12, 0, tzinfo=utc),
            end_time=datetime.datetime(2024, 1, 1, 13, 0, tzinfo=utc),
            attrs=[TRPAttribute.NET_ISOLATION],
        )

        attr = tro.add_attribute(
            TROAttributeType.IDENTIFIES_ALL_INPUT,
            warranted_by=["trp/0/attribute/0", "trp/1/attribute/0"],
        )

        assert attr.warranted_by_ids == ["trp/0/attribute/0", "trp/1/attribute/0"]
        warrants = tro.to_jsonld()["@graph"][0]["trov:hasAttribute"][0][
            "trov:warrantedBy"
        ]
        assert warrants == [{"@id": "trp/0/attribute/0"}, {"@id": "trp/1/attribute/0"}]

    def test_capability_paired_type_not_by_a_performance_attribute(self):
        """The six types TROV pairs with a capability take that capability
        directly, not a performance attribute."""
        with pytest.raises(ValueError, match="not by the performance attribute"):
            _make_tro().add_attribute(
                TROAttributeType.CODE_INCLUDED,
                warranted_by=[CODE_CAP, "trp/0/attribute/0"],
            )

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

    @pytest.mark.parametrize("where", ["TRO attribute", "performance attribute"])
    def test_attribute_has_one_type(self, where):
        """TROV gives an attribute one @type, a string; a declaration with
        several cannot be read."""
        jld = _make_tro().to_jsonld()
        graph = jld["@graph"][0]
        if where == "TRO attribute":
            graph["trov:hasAttribute"] = [
                {
                    "@id": "tro/attribute/0",
                    "@type": ["trov:CodeIncludedInTROPackage", "ex:Claim"],
                    "trov:warrantedBy": {"@id": CODE_CAP},
                }
            ]
        else:
            graph["trov:hasPerformance"][0]["trov:hasPerformanceAttribute"][0][
                "@type"
            ] = ["trov:InternetIsolation"]

        with pytest.raises(RuntimeError, match=f"A {where} has one @type"):
            TransparentResearchObject.from_jsonld(jld)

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


class TestAttributeReviewFixes:
    def _jsonld_with_attribute(self, warranted_by):
        """A declaration from _make_tro, with one TRO attribute as loaded."""
        jld = _make_tro().to_jsonld()
        jld["@graph"][0]["trov:hasAttribute"] = [
            {
                "@id": "tro/attribute/0",
                "@type": "trov:CodeIncludedInTROPackage",
                "trov:warrantedBy": warranted_by,
            }
        ]
        return jld

    @pytest.mark.parametrize(
        "warranted_by, message",
        [
            ([], "at least one warrant"),
            ({"@id": "trp/9/attribute/0"}, "neither a capability"),
            ({"@id": ISOLATION_CAP}, "is not a 'trov:CanEnsureCode"),
        ],
    )
    def test_save_checks_loaded_warrants(self, tmp_path, warranted_by, message):
        """What add_attribute refuses is not written back out on save."""
        tro = TransparentResearchObject.from_jsonld(
            self._jsonld_with_attribute(warranted_by)
        )
        with pytest.raises(ValueError, match=f"tro/attribute/0: .*{message}"):
            tro.save(tmp_path / "tro.jsonld")

    def test_save_accepts_custom_type_warranted_by_any_capability(self, tmp_path):
        jld = self._jsonld_with_attribute({"@id": ISOLATION_CAP})
        jld["@graph"][0]["trov:hasAttribute"][0]["@type"] = "ex:Claim"
        TransparentResearchObject.from_jsonld(jld).save(tmp_path / "tro.jsonld")

    def test_capability_built_with_full_iri_type(self):
        tro = _make_tro()
        tro.trs.capabilities[0] = TRSCapability(
            CODE_CAP,
            "https://w3id.org/trace/trov/0.2#CanEnsureCodeIncludedInTROPackage",
        )

        attr = tro.add_attribute(TROAttributeType.CODE_INCLUDED)

        assert attr.warranted_by_ids == [CODE_CAP]

    def test_full_iri_attribute_type_is_accepted(self):
        attr = _make_tro().add_attribute(
            "https://w3id.org/trace/trov/0.2#CodeIncludedInTROPackage"
        )
        assert attr.attribute_type == "trov:CodeIncludedInTROPackage"

    def test_new_id_skips_taken_ones(self):
        tro = TransparentResearchObject.from_jsonld(
            self._jsonld_with_attribute({"@id": CODE_CAP})
        )
        tro.attributes[0].attribute_id = "tro/attribute/1"

        attr = tro.add_attribute(TROAttributeType.CODE_INCLUDED)

        assert attr.attribute_id == "tro/attribute/2"

    def test_repeated_warrant_is_recorded_once(self):
        attr = _make_tro().add_attribute(
            TROAttributeType.CODE_INCLUDED, warranted_by=[CODE_CAP, CODE_CAP]
        )
        assert attr.warranted_by_ids == [CODE_CAP]


class TestAttributeCommandReviewFixes:
    def _run(self, *args):
        return CliRunner().invoke(cli, list(args))

    def test_add_needs_an_existing_declaration(self, tmp_path):
        missing = tmp_path / "missing.jsonld"

        result = self._run(
            "--declaration",
            str(missing),
            "attribute",
            "add",
            "trov:CodeIncludedInTROPackage",
        )

        assert result.exit_code == 1
        assert "does not exist" in result.output
        assert not missing.exists()

    def test_add_without_declaration(self):
        result = self._run("attribute", "add", "trov:CodeIncludedInTROPackage")
        assert result.exit_code == 2
        assert "--declaration is required" in result.output

    def test_save_error_is_reported_cleanly(self, declaration):
        """A declaration that loads but cannot be saved -- here, a legacy
        relative TRS @id -- is reported without a traceback."""
        data = json.loads(declaration.read_text())
        data["@graph"][0]["trov:wasAssembledBy"]["@id"] = "trs"
        declaration.write_text(json.dumps(data))

        result = self._run(
            "--declaration",
            str(declaration),
            "attribute",
            "add",
            "trov:CodeIncludedInTROPackage",
        )

        assert result.exit_code == 1
        assert "TRS @id" in result.output
        assert isinstance(result.exception, SystemExit)

    def test_list_and_report_show_types_as_trov_names(self, declaration, tmp_path):
        data = json.loads(declaration.read_text())
        data["@graph"][0]["trov:hasAttribute"] = [
            {
                "@id": "tro/attribute/0",
                "@type": "https://w3id.org/trace/trov/0.2#CodeIncludedInTROPackage",
                "trov:warrantedBy": {"@id": CODE_CAP},
            }
        ]
        declaration.write_text(json.dumps(data))

        result = self._run("--declaration", str(declaration), "attribute", "list")

        assert result.exit_code == 0, result.output
        assert result.output == (
            "Attribute(id=tro/attribute/0): trov:CodeIncludedInTROPackage "
            f"(warranted by {CODE_CAP})\n"
        )

        import pathlib

        import tro_utils

        template = pathlib.Path(tro_utils.__file__).parent / "default.jinja2"
        report = tmp_path / "report.md"
        TRO(filepath=str(declaration)).generate_report(str(template), str(report))
        assert f"| trov:CodeIncludedInTROPackage | {CODE_CAP} |" in report.read_text()


TROV = "https://w3id.org/trace/trov/0.2#"


class TestTrovIriReferences:
    def test_profile_capability_without_id_is_named_by_trov_name(self):
        """However its type is written, the capability keeps the id earlier
        declarations gave it, and -w names it the way the help suggests."""
        cap = TRSCapability.from_profile_entry(
            {"@type": TROV + "CanEnsureCodeIncludedInTROPackage"}
        )
        assert cap.capability_id == "trov:CanEnsureCodeIncludedInTROPackage"

        tro = _make_tro()
        tro.trs.capabilities[0] = cap
        attr = tro.add_attribute(
            TROAttributeType.CODE_INCLUDED,
            warranted_by="trov:CanEnsureCodeIncludedInTROPackage",
        )
        assert attr.warranted_by_ids == ["trov:CanEnsureCodeIncludedInTROPackage"]

    @pytest.mark.parametrize(
        "capability_id, warrant",
        [
            (
                TROV + "CanEnsureCodeIncludedInTROPackage",
                "trov:CanEnsureCodeIncludedInTROPackage",
            ),
            (
                "trov:CanEnsureCodeIncludedInTROPackage",
                TROV + "CanEnsureCodeIncludedInTROPackage",
            ),
        ],
    )
    def test_warrant_in_either_form_names_the_capability(
        self, tmp_path, capability_id, warrant
    ):
        """In JSON-LD both forms are one reference, so a declaration that
        mixes them is saved."""
        jld = _make_tro().to_jsonld()
        graph = jld["@graph"][0]
        graph["trov:wasAssembledBy"]["trov:hasCapability"][0]["@id"] = capability_id
        graph["trov:hasAttribute"] = [
            {
                "@id": "tro/attribute/0",
                "@type": "trov:CodeIncludedInTROPackage",
                "trov:warrantedBy": {"@id": warrant},
            }
        ]
        TransparentResearchObject.from_jsonld(jld).save(tmp_path / "tro.jsonld")

    @pytest.mark.parametrize(
        "capability_id, warrant",
        [
            (
                "trov:CanEnsureCodeIncludedInTROPackage",
                TROV + "CanEnsureCodeIncludedInTROPackage",
            ),
            (
                TROV + "CanEnsureCodeIncludedInTROPackage",
                "trov:CanEnsureCodeIncludedInTROPackage",
            ),
        ],
    )
    def test_warrant_is_recorded_as_the_capability_id(self, capability_id, warrant):
        """The spec has a reference match the @id of its definition, so the
        capability's own @id is written, however -w spelled it."""
        tro = _make_tro()
        tro.trs.capabilities[0].capability_id = capability_id

        attr = tro.add_attribute(TROAttributeType.CODE_INCLUDED, warranted_by=warrant)

        assert attr.warranted_by_ids == [capability_id]

    def test_one_warrant_in_two_forms_is_recorded_once(self):
        tro = _make_tro()
        tro.trs.capabilities[0].capability_id = "trov:CanEnsureCodeIncludedInTROPackage"

        attr = tro.add_attribute(
            TROAttributeType.CODE_INCLUDED,
            warranted_by=[
                "trov:CanEnsureCodeIncludedInTROPackage",
                TROV + "CanEnsureCodeIncludedInTROPackage",
            ],
        )

        assert attr.warranted_by_ids == ["trov:CanEnsureCodeIncludedInTROPackage"]


class TestMalformedWarrants:
    @pytest.mark.parametrize(
        "attribute, message",
        [
            ({}, "at least one warrant"),
            ({"trov:warrantedBy": CODE_CAP}, "is not a reference"),
            (
                {"trov:warrantedBy": [{"@id": CODE_CAP}, "trp/0/attribute/0"]},
                "is not a reference",
            ),
            # More than a reference: written back as one, the rest would be
            # lost, so it is kept as written and reported instead.
            (
                {
                    "trov:warrantedBy": {
                        "@id": CODE_CAP,
                        "@type": "trov:CanEnsureCodeIncludedInTROPackage",
                    }
                },
                "is not a reference",
            ),
        ],
    )
    def test_load_then_report_on_save(self, tmp_path, attribute, message):
        """Loaded, not crashed on, and reported when saving -- a bare string
        is a literal in JSON-LD, not a reference."""
        jld = _make_tro().to_jsonld()
        jld["@graph"][0]["trov:hasAttribute"] = [
            {
                "@id": "tro/attribute/0",
                "@type": "trov:CodeIncludedInTROPackage",
                **attribute,
            }
        ]

        tro = TransparentResearchObject.from_jsonld(jld)

        with pytest.raises(ValueError, match=f"tro/attribute/0: .*{message}"):
            tro.save(tmp_path / "tro.jsonld")

    def test_unreadable_warrant_is_kept_in_the_jsonld(self):
        jld = _make_tro().to_jsonld()
        jld["@graph"][0]["trov:hasAttribute"] = [
            {
                "@id": "tro/attribute/0",
                "@type": "trov:CodeIncludedInTROPackage",
                "trov:warrantedBy": CODE_CAP,
            }
        ]

        out = TransparentResearchObject.from_jsonld(jld).to_jsonld()

        assert out["@graph"][0]["trov:hasAttribute"][0]["trov:warrantedBy"] == CODE_CAP


class TestAttributeCommandErrors:
    @pytest.mark.parametrize(
        "command", [["add", "trov:CodeIncludedInTROPackage"], ["list"]]
    )
    def test_unreadable_declaration(self, declaration, command):
        data = json.loads(declaration.read_text())
        data["@context"]["trov"] = "https://w3id.org/trace/trov/0.1#"
        data["@graph"][0]["trov:vocabularyVersion"] = "0.1"
        declaration.write_text(json.dumps(data))

        result = CliRunner().invoke(
            cli, ["--declaration", str(declaration), "attribute", *command]
        )

        assert result.exit_code == 1
        assert "tro-utils < 0.8.0" in result.output
        assert isinstance(result.exception, SystemExit)


def test_report_capabilities_show_trov_names(tmp_path):
    import pathlib

    import tro_utils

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
                        "@type": TROV + "CanEnsureCodeIncludedInTROPackage",
                    }
                ],
            }
        )
    )
    tro = TRO(filepath=str(tmp_path / "tro.jsonld"), profile=str(profile))
    tro.add_arrangement(str(workspace), comment="snap")
    template = pathlib.Path(tro_utils.__file__).parent / "default.jinja2"
    report = tmp_path / "report.md"

    tro.generate_report(str(template), str(report))

    assert (
        f"| trov:CanEnsureCodeIncludedInTROPackage | {CODE_CAP} |" in report.read_text()
    )


class TestPerformanceAttributeWarrantsOnSave:
    """A performance claiming an attribute is warranted by a capability of
    the type TROV pairs with it -- on save as on add."""

    def _jsonld_with_warrant(self, warrant):
        jld = _make_tro().to_jsonld()
        jld["@graph"][0]["trov:hasPerformance"][0]["trov:hasPerformanceAttribute"][0][
            "trov:warrantedBy"
        ] = {"@id": warrant}
        return jld

    @pytest.mark.parametrize(
        "warrant, message",
        [
            (CODE_CAP, "is not a 'trov:CanProvideInternetIsolation' capability"),
            ("https://trs.example.org/elsewhere", "is not a capability of the TRS"),
        ],
    )
    def test_save_refuses(self, tmp_path, warrant, message):
        tro = TransparentResearchObject.from_jsonld(self._jsonld_with_warrant(warrant))
        with pytest.raises(ValueError, match=f"trp/0/attribute/0: .*{message}"):
            tro.save(tmp_path / "tro.jsonld")

    def test_save_accepts_the_paired_capability_in_either_form(self, tmp_path):
        jld = self._jsonld_with_warrant(ISOLATION_CAP)
        graph = jld["@graph"][0]
        graph["trov:wasAssembledBy"]["trov:hasCapability"][1][
            "@id"
        ] = "trov:CanProvideInternetIsolation"
        graph["trov:hasPerformance"][0]["trov:hasPerformanceAttribute"][0][
            "trov:warrantedBy"
        ] = {"@id": TROV + "CanProvideInternetIsolation"}

        TransparentResearchObject.from_jsonld(jld).save(tmp_path / "tro.jsonld")

    def test_save_accepts_custom_type_warranted_by_any_capability(self, tmp_path):
        jld = self._jsonld_with_warrant(CODE_CAP)
        jld["@graph"][0]["trov:hasPerformance"][0]["trov:hasPerformanceAttribute"][0][
            "@type"
        ] = "ex:Audited"
        jld["@graph"][0]["trov:wasAssembledBy"]["trov:customTerm"] = [
            {"@id": "ex:Audited", "rdfs:subClassOf": {"@id": "trov:TRPAttributeType"}}
        ]

        TransparentResearchObject.from_jsonld(jld).save(tmp_path / "tro.jsonld")


class TestWarrantsAlongsideTheFittingOne:
    """At least one warrant must be the one TROV names; extra warrants TROV
    rules out are refused, and ones it says nothing about are allowed."""

    def _tro(self):
        tro = _make_tro()
        tro.trs.capabilities += [
            TRSCapability("trov:CanExcludeInputs", "trov:CanExcludeInputs"),
            TRSCapability("trov:CanExcludeOutputs", "trov:CanExcludeOutputs"),
            TRSCapability("https://trs.example.org/archive", "ex:CanArchive"),
        ]
        tro.trs.custom_terms = [
            CustomTerm("ex:CanArchive", {"@id": "trov:TRSCapabilityType"})
        ]
        return tro

    @pytest.mark.parametrize(
        "extra",
        [
            "https://example.com/something/something",
            "https://trs.example.org/archive",
        ],
    )
    def test_outside_or_custom_extra_is_allowed(self, extra):
        attr = self._tro().add_attribute(
            TROAttributeType.EXCLUDE_INPUT,
            warranted_by=["trov:CanExcludeInputs", extra],
        )
        assert attr.warranted_by_ids == ["trov:CanExcludeInputs", extra]

    def test_capability_of_another_trov_type_is_refused(self):
        with pytest.raises(ValueError, match="'trov:CanExcludeOutputs' is not a"):
            self._tro().add_attribute(
                TROAttributeType.EXCLUDE_INPUT,
                warranted_by=["trov:CanExcludeInputs", "trov:CanExcludeOutputs"],
            )

    @pytest.mark.parametrize(
        "warrants",
        [
            ["https://example.com/something/something"],
            ["https://trs.example.org/archive"],
        ],
    )
    def test_a_fitting_warrant_is_required(self, warrants):
        with pytest.raises(
            ValueError, match="needs a 'trov:CanExcludeInputs' capability"
        ):
            self._tro().add_attribute(
                TROAttributeType.EXCLUDE_INPUT, warranted_by=warrants
            )

    def test_identifies_all_input_data_needs_a_performance_attribute(self):
        with pytest.raises(ValueError, match="needs a performance attribute"):
            self._tro().add_attribute(
                TROAttributeType.IDENTIFIES_ALL_INPUT,
                warranted_by=["https://example.com/something/something"],
            )

    def test_identifies_all_input_data_with_outside_extra(self):
        attr = self._tro().add_attribute(
            TROAttributeType.IDENTIFIES_ALL_INPUT,
            warranted_by=["trp/0/attribute/0", "https://example.com/audit"],
        )
        assert attr.warranted_by_ids == [
            "trp/0/attribute/0",
            "https://example.com/audit",
        ]

    @pytest.mark.parametrize(
        "extra",
        [
            "trov:CanExcludeInputsElsewhere",
            TROV + "CanExcludeOutputs#not-here",
            "trp/9/attribute/0",
        ],
    )
    def test_reference_naming_nothing_here_is_refused(self, extra):
        """A TROV term, or a relative @id, names no resource outside."""
        with pytest.raises(ValueError, match="neither a capability"):
            self._tro().add_attribute(
                TROAttributeType.EXCLUDE_INPUT,
                warranted_by=["trov:CanExcludeInputs", extra],
            )

    def test_same_rules_on_save(self, tmp_path):
        tro = self._tro()
        tro.add_attribute(
            TROAttributeType.EXCLUDE_INPUT,
            warranted_by=["trov:CanExcludeInputs", "https://example.com/x"],
        )
        tro.save(tmp_path / "tro.jsonld")

        tro.attributes[0].warranted_by_ids.append("trov:CanExcludeOutputs")
        with pytest.raises(ValueError, match="tro/attribute/0: .*is not a"):
            tro.save(tmp_path / "tro.jsonld")

    def test_custom_type_may_take_a_performance_attribute(self, tmp_path):
        jld = self._tro().to_jsonld()
        jld["@graph"][0]["trov:hasAttribute"] = [
            {
                "@id": "tro/attribute/0",
                "@type": "ex:Claim",
                "trov:warrantedBy": {"@id": "trp/0/attribute/0"},
            }
        ]
        TransparentResearchObject.from_jsonld(jld).save(tmp_path / "tro.jsonld")


class TestMalformedPerformanceAttributeWarrants:
    """A performance attribute is warranted by exactly one reference; a
    declaration giving none, or something else, loads and is reported when
    saved, rather than crashing the loader."""

    @pytest.mark.parametrize(
        "warrant, message",
        [
            (None, "has no trov:warrantedBy"),
            (ISOLATION_CAP, "is not one reference"),
            ([{"@id": ISOLATION_CAP}], "is not one reference"),
            ({"@id": ISOLATION_CAP, "@type": "x:Y"}, "is not one reference"),
            ({"@id": 3}, "is not one reference"),
        ],
    )
    def test_load_then_report_on_save(self, tmp_path, warrant, message):
        jld = _make_tro().to_jsonld()
        attribute = jld["@graph"][0]["trov:hasPerformance"][0][
            "trov:hasPerformanceAttribute"
        ][0]
        if warrant is None:
            del attribute["trov:warrantedBy"]
        else:
            attribute["trov:warrantedBy"] = warrant

        tro = TransparentResearchObject.from_jsonld(jld)

        written = tro.to_jsonld()["@graph"][0]["trov:hasPerformance"][0][
            "trov:hasPerformanceAttribute"
        ][0]
        assert written.get("trov:warrantedBy") == warrant
        with pytest.raises(ValueError, match=f"trp/0/attribute/0: .*{message}"):
            tro.save(tmp_path / "tro.jsonld")

    def test_cli_reports_it(self, tmp_path):
        jld = _make_tro().to_jsonld()
        attribute = jld["@graph"][0]["trov:hasPerformance"][0][
            "trov:hasPerformanceAttribute"
        ][0]
        attribute["trov:warrantedBy"] = ISOLATION_CAP
        path = tmp_path / "tro.jsonld"
        path.write_text(json.dumps(jld))

        listed = CliRunner().invoke(
            cli, ["--declaration", str(path), "performance", "list", "-v"]
        )

        assert listed.exit_code == 0, listed.output
        assert "trov:InternetIsolation" in listed.output
