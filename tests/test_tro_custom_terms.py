"""Tests for custom capability and performance attribute types, declared
under the TRS's ``trov:customTerm``."""

import datetime
import json

import pytest
from click.testing import CliRunner

from tro_utils import TRPAttribute
from tro_utils.cli import cli
from tro_utils.models import (
    CustomTerm,
    TransparentResearchObject,
    TrustedResearchSystem,
    TRSCapability,
)

TRS_ID = "https://trs.example.org/"
TROV = "https://w3id.org/trace/trov/0.2#"
AUDIT_CAP = "https://trs.example.org/capability/audit-logging"
ISOLATION_CAP = "https://trs.example.org/capability/internet-isolation"
UTC = datetime.timezone.utc
START = datetime.datetime(2024, 1, 1, 10, 0, tzinfo=UTC)
END = datetime.datetime(2024, 1, 1, 11, 0, tzinfo=UTC)

CAPABILITY_TERM = {
    "@id": "mytrs:CanProvideAuditLogging",
    "rdfs:subClassOf": {"@id": "trov:TRSCapabilityType"},
}
ATTRIBUTE_TERM = {
    "@id": "mytrs:AuditLogging",
    "rdfs:subClassOf": {"@id": "trov:TRPAttributeType"},
}

PROFILE = {
    "@id": TRS_ID,
    "trov:hasCapability": [
        {"@id": ISOLATION_CAP, "@type": "trov:CanProvideInternetIsolation"},
        {"@id": AUDIT_CAP, "@type": "mytrs:CanProvideAuditLogging"},
    ],
    "trov:customTerm": [CAPABILITY_TERM, ATTRIBUTE_TERM],
}


def _make_tro(profile=PROFILE):
    return TransparentResearchObject(trs=TrustedResearchSystem.from_profile(profile))


def _add(tro, *attrs):
    return tro.add_performance(start_time=START, end_time=END, attrs=list(attrs))


class TestCustomTerm:
    @pytest.mark.parametrize("entry", [CAPABILITY_TERM, ATTRIBUTE_TERM])
    def test_declares_either_extensible_class(self, entry):
        term = CustomTerm.from_profile_entry(entry)
        assert term.to_jsonld() == entry

    def test_superclass_in_full_is_accepted(self):
        term = CustomTerm.from_profile_entry(
            {"@id": "mytrs:X", "rdfs:subClassOf": {"@id": TROV + "TRSCapabilityType"}}
        )
        assert term.superclass == "trov:TRSCapabilityType"

    def test_other_keys_are_kept(self):
        entry = {**CAPABILITY_TERM, "rdfs:label": "Audit logging"}
        assert CustomTerm.from_profile_entry(entry).to_jsonld() == entry

    @pytest.mark.parametrize(
        "term_id",
        ["AuditLogging", "trov:AuditLogging", TROV + "AuditLogging", None, 5],
    )
    def test_id_outside_trov_and_an_iri(self, term_id):
        with pytest.raises(ValueError, match="outside the TROV namespace"):
            CustomTerm.from_profile_entry({**CAPABILITY_TERM, "@id": term_id})

    @pytest.mark.parametrize(
        "subclass_of",
        [
            None,
            "trov:TRSCapabilityType",
            {"@id": "trov:CanProvideInternetIsolation"},
            {"@id": "trov:TRSCapability"},
            {"@id": "trov:TRSCapabilityType", "rdfs:label": "x"},
            [{"@id": "trov:TRSCapabilityType"}],
            {"@id": "mytrs:Other"},
        ],
    )
    def test_extends_one_extensible_class(self, subclass_of):
        entry = {"@id": "mytrs:X"}
        if subclass_of is not None:
            entry["rdfs:subClassOf"] = subclass_of
        with pytest.raises(ValueError, match="rdfs:subClassOf must be one reference"):
            CustomTerm.from_profile_entry(entry)

    def test_entry_is_a_node(self):
        with pytest.raises(ValueError, match="is a node"):
            CustomTerm.from_profile_entry("mytrs:X")


class TestProfile:
    def test_loads(self):
        trs = TrustedResearchSystem.from_profile(PROFILE)

        assert [t.term_id for t in trs.custom_terms] == [
            "mytrs:CanProvideAuditLogging",
            "mytrs:AuditLogging",
        ]
        assert "trov:customTerm" not in trs.extra_fields
        assert trs.to_jsonld()["trov:customTerm"] == [CAPABILITY_TERM, ATTRIBUTE_TERM]

    def test_one_entry_needs_no_array(self):
        trs = TrustedResearchSystem.from_profile(
            {**PROFILE, "trov:customTerm": CAPABILITY_TERM}
        )
        assert len(trs.custom_terms) == 1

    def test_read_in_full(self):
        profile = {k: v for k, v in PROFILE.items() if k != "trov:customTerm"}
        profile[TROV + "customTerm"] = PROFILE["trov:customTerm"]

        trs = TrustedResearchSystem.from_profile(profile)

        assert len(trs.custom_terms) == 2

    def test_given_twice_is_refused(self):
        with pytest.raises(ValueError, match="trov:customTerm is given more than"):
            TrustedResearchSystem.from_profile(
                {**PROFILE, TROV + "customTerm": PROFILE["trov:customTerm"]}
            )

    def test_null_is_dropped(self):
        trs = TrustedResearchSystem.from_profile(
            {"@id": TRS_ID, "trov:customTerm": None}
        )
        assert trs.custom_terms == []
        assert "trov:customTerm" not in trs.to_jsonld()

    def test_no_custom_terms_writes_none(self):
        trs = TrustedResearchSystem.from_profile({"@id": TRS_ID})
        assert "trov:customTerm" not in trs.to_jsonld()

    def test_malformed_entry_is_refused(self):
        with pytest.raises(ValueError, match="custom term 'trov:X'"):
            TrustedResearchSystem.from_profile(
                {**PROFILE, "trov:customTerm": [{**CAPABILITY_TERM, "@id": "trov:X"}]}
            )

    def test_duplicate_is_refused(self):
        with pytest.raises(ValueError, match="custom term .* more than once"):
            TrustedResearchSystem.from_profile(
                {**PROFILE, "trov:customTerm": [CAPABILITY_TERM, CAPABILITY_TERM]}
            )

    def test_undeclared_capability_type_is_refused(self):
        with pytest.raises(
            ValueError,
            match=f"capability '{AUDIT_CAP}': 'mytrs:CanProvideAuditLogging' is "
            f"not a capability type TROV defines, nor one the TRS declares",
        ):
            TrustedResearchSystem.from_profile(
                {**PROFILE, "trov:customTerm": [ATTRIBUTE_TERM]}
            )

    def test_capability_type_declared_as_attribute_type_is_refused(self):
        with pytest.raises(
            ValueError, match="as a subclass of 'trov:TRPAttributeType'"
        ):
            TrustedResearchSystem.from_profile(
                {
                    **PROFILE,
                    "trov:customTerm": [
                        {**ATTRIBUTE_TERM, "@id": "mytrs:CanProvideAuditLogging"}
                    ],
                }
            )

    def test_custom_typed_capability_needs_an_id(self):
        with pytest.raises(
            ValueError, match="'mytrs:CanProvideAuditLogging' needs an @id"
        ):
            TrustedResearchSystem.from_profile(
                {
                    **PROFILE,
                    "trov:hasCapability": [{"@type": "mytrs:CanProvideAuditLogging"}],
                }
            )

    def test_capability_with_the_id_of_a_custom_term_is_refused(self):
        with pytest.raises(
            ValueError,
            match="capability 'mytrs:CanProvideAuditLogging' has the @id of a custom",
        ):
            TrustedResearchSystem.from_profile(
                {
                    **PROFILE,
                    "trov:hasCapability": [
                        {
                            "@id": "mytrs:CanProvideAuditLogging",
                            "@type": "mytrs:CanProvideAuditLogging",
                        }
                    ],
                }
            )

    def test_declaration_is_matched_as_written(self):
        """A prefix cannot be expanded without the declaration's context."""
        profile = {
            **PROFILE,
            "trov:customTerm": [
                {
                    **CAPABILITY_TERM,
                    "@id": "https://example.org/mytrs#CanProvideAuditLogging",
                }
            ],
        }
        with pytest.raises(ValueError, match="nor one the TRS declares"):
            TrustedResearchSystem.from_profile(profile)


class TestSave:
    def test_round_trip(self, tmp_path):
        tro = _make_tro()
        _add(tro, ("mytrs:AuditLogging", AUDIT_CAP))
        path = tmp_path / "tro.jsonld"

        tro.save(path)
        loaded = TransparentResearchObject.load(path)
        loaded.save(path)

        trs = json.loads(path.read_text())["@graph"][0]["trov:wasAssembledBy"]
        assert trs["trov:customTerm"] == [CAPABILITY_TERM, ATTRIBUTE_TERM]
        assert loaded.trs.custom_terms == tro.trs.custom_terms

    def _jsonld(self):
        tro = _make_tro()
        _add(tro, ("mytrs:AuditLogging", AUDIT_CAP))
        return tro.to_jsonld()

    def _trs(self, jld):
        return jld["@graph"][0]["trov:wasAssembledBy"]

    @pytest.mark.parametrize(
        "custom_terms, message",
        [
            (
                ["mytrs:AuditLogging"],
                "trov:customTerm entry 'mytrs:AuditLogging' is not a node",
            ),
            (
                [CAPABILITY_TERM, {**ATTRIBUTE_TERM, "rdfs:subClassOf": None}],
                "custom term 'mytrs:AuditLogging': rdfs:subClassOf",
            ),
            (
                [CAPABILITY_TERM, ATTRIBUTE_TERM, ATTRIBUTE_TERM],
                "custom term 'mytrs:AuditLogging' more than once",
            ),
            (
                [ATTRIBUTE_TERM],
                f"{AUDIT_CAP}: 'mytrs:CanProvideAuditLogging' is not a capability type",
            ),
            (
                [
                    CAPABILITY_TERM,
                    ATTRIBUTE_TERM,
                    {
                        "@id": AUDIT_CAP,
                        "rdfs:subClassOf": {"@id": "trov:TRSCapabilityType"},
                    },
                ],
                f"Capability '{AUDIT_CAP}' has the @id of a custom term",
            ),
            (
                [CAPABILITY_TERM],
                "trp/0/attribute/0: 'mytrs:AuditLogging' is not a performance "
                "attribute type",
            ),
        ],
    )
    def test_loads_but_is_not_saved(self, tmp_path, custom_terms, message):
        jld = self._jsonld()
        self._trs(jld)["trov:customTerm"] = custom_terms

        tro = TransparentResearchObject.from_jsonld(jld)

        with pytest.raises(ValueError, match=message):
            tro.save(tmp_path / "tro.jsonld")

    def test_unreadable_entry_is_written_back(self):
        jld = self._jsonld()
        self._trs(jld)["trov:customTerm"] = [CAPABILITY_TERM, "mytrs:AuditLogging"]

        tro = TransparentResearchObject.from_jsonld(jld)

        assert tro.trs.unreadable_custom_terms == ["mytrs:AuditLogging"]
        assert self._trs(tro.to_jsonld())["trov:customTerm"] == [
            CAPABILITY_TERM,
            "mytrs:AuditLogging",
        ]

    def test_custom_tro_attribute_type_is_not_saved(self, tmp_path):
        jld = self._jsonld()
        jld["@graph"][0]["trov:hasAttribute"] = [
            {
                "@id": "tro/attribute/0",
                "@type": "mytrs:Whatever",
                "trov:warrantedBy": {"@id": AUDIT_CAP},
            }
        ]

        tro = TransparentResearchObject.from_jsonld(jld)

        with pytest.raises(
            ValueError, match="tro/attribute/0: 'mytrs:Whatever' is not a TRO"
        ):
            tro.save(tmp_path / "tro.jsonld")

    def test_declaration_without_custom_terms_is_not_saved(self, tmp_path):
        """One written before tro-utils required the declaration."""
        jld = self._jsonld()
        del self._trs(jld)["trov:customTerm"]

        with pytest.raises(ValueError, match="nor one the TRS declares"):
            TransparentResearchObject.from_jsonld(jld).save(tmp_path / "tro.jsonld")


class TestAddPerformance:
    def test_custom_type_with_its_warrant(self):
        perf = _add(_make_tro(), ("mytrs:AuditLogging", AUDIT_CAP))

        assert perf.attributes[0].to_jsonld() == {
            "@id": "trp/0/attribute/0",
            "@type": "mytrs:AuditLogging",
            "trov:warrantedBy": {"@id": AUDIT_CAP},
        }

    def test_custom_type_may_be_warranted_by_a_trov_capability(self):
        perf = _add(_make_tro(), ("mytrs:AuditLogging", ISOLATION_CAP))
        assert perf.attributes[0].warranted_by_id == ISOLATION_CAP

    def test_custom_type_needs_a_warrant(self):
        tro = _make_tro()
        with pytest.raises(ValueError, match="name the TRS capability that warrants"):
            _add(tro, "mytrs:AuditLogging")
        assert tro.performances == []

    @pytest.mark.parametrize(
        "attr", [("trov:InternetIsolation",), ("mytrs:AuditLogging", AUDIT_CAP, "x")]
    )
    def test_tuple_of_wrong_size_is_refused(self, attr):
        tro = _make_tro()
        with pytest.raises(ValueError, match=r"not a type or a \(type, capability_id"):
            _add(tro, attr)
        assert tro.performances == []

    def test_undeclared_type_is_refused(self):
        with pytest.raises(ValueError, match="'mytrs:Other' is not a performance"):
            _add(_make_tro(), ("mytrs:Other", AUDIT_CAP))

    def test_capability_type_is_refused(self):
        with pytest.raises(ValueError, match="not of 'trov:TRPAttributeType'"):
            _add(_make_tro(), ("mytrs:CanProvideAuditLogging", AUDIT_CAP))

    def test_warrant_must_be_a_capability_of_the_trs(self):
        with pytest.raises(ValueError, match="is not a capability of the TRS"):
            _add(_make_tro(), ("mytrs:AuditLogging", "https://example.org/other"))

    def test_trov_type_may_name_its_warrant(self):
        """When the TRS has more than one capability of the paired type."""
        other = "https://trs.example.org/capability/firewall"
        tro = _make_tro()
        tro.trs.capabilities.append(
            TRSCapability(other, "trov:CanProvideInternetIsolation")
        )

        perf = _add(tro, TRPAttribute.NET_ISOLATION, ("trov:InternetIsolation", other))

        assert [a.warranted_by_id for a in perf.attributes] == [ISOLATION_CAP, other]

    def test_trov_type_warrant_must_be_the_paired_capability(self):
        with pytest.raises(
            ValueError, match="is not a 'trov:CanProvideInternetIsolation' capability"
        ):
            _add(_make_tro(), ("trov:InternetIsolation", AUDIT_CAP))

    def test_warrant_is_recorded_as_the_capability_id(self):
        profile = {
            **PROFILE,
            "trov:hasCapability": [
                {"@type": "trov:CanProvideInternetIsolation"},
                {"@id": AUDIT_CAP, "@type": "mytrs:CanProvideAuditLogging"},
            ],
        }
        perf = _add(
            _make_tro(profile),
            (TRPAttribute.NET_ISOLATION, TROV + "CanProvideInternetIsolation"),
        )
        assert perf.attributes[0].warranted_by_id == "trov:CanProvideInternetIsolation"

    def test_undefined_trov_type_is_still_refused(self):
        with pytest.raises(ValueError, match="not a performance attribute type; TROV"):
            _add(_make_tro(), ("trov:AuditLogging", AUDIT_CAP))


@pytest.fixture
def declaration(tmp_path):
    profile = tmp_path / "trs.jsonld"
    profile.write_text(json.dumps(PROFILE))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "run.py").write_text("print('hi')\n")
    path = tmp_path / "tro.jsonld"
    result = CliRunner().invoke(
        cli,
        [
            "--declaration",
            str(path),
            "--profile",
            str(profile),
            "arrangement",
            "add",
            "-m",
            "Before",
            str(workspace),
        ],
    )
    assert result.exit_code == 0, result.output
    return path


class TestCLI:
    def _add(self, declaration, *args):
        return CliRunner().invoke(
            cli,
            [
                "--declaration",
                str(declaration),
                "performance",
                "add",
                "-m",
                "Run",
                *args,
            ],
        )

    def _attributes(self, declaration):
        graph = json.loads(declaration.read_text())["@graph"][0]
        return graph["trov:hasPerformance"][0]["trov:hasPerformanceAttribute"]

    def test_custom_type_with_warrant(self, declaration):
        result = self._add(
            declaration,
            "-a",
            "trov:InternetIsolation",
            "-a",
            f"mytrs:AuditLogging={AUDIT_CAP}",
        )

        assert result.exit_code == 0, result.output
        assert [
            (a["@type"], a["trov:warrantedBy"]) for a in self._attributes(declaration)
        ] == [
            ("trov:InternetIsolation", {"@id": ISOLATION_CAP}),
            ("mytrs:AuditLogging", {"@id": AUDIT_CAP}),
        ]

    def test_list_verbose_shows_custom_type(self, declaration):
        self._add(declaration, "-a", f"mytrs:AuditLogging={AUDIT_CAP}")

        result = CliRunner().invoke(
            cli, ["--declaration", str(declaration), "performance", "list", "-v"]
        )

        assert "    - mytrs:AuditLogging\n" in result.output

    @pytest.mark.parametrize(
        "attribute, message",
        [
            ("mytrs:AuditLogging", "name the TRS capability that warrants it"),
            (f"mytrs:Other={AUDIT_CAP}", "nor one the TRS declares"),
            ("trov:Nope", "not a performance attribute type; TROV defines"),
        ],
    )
    def test_errors(self, declaration, attribute, message):
        result = self._add(declaration, "-a", attribute)

        assert result.exit_code == 1
        assert message in result.output
        graph = json.loads(declaration.read_text())["@graph"][0]
        assert not graph.get("trov:hasPerformance")

    @pytest.mark.parametrize("attribute", ["trov:InternetIsolation=", f"={AUDIT_CAP}"])
    def test_empty_side_is_a_usage_error(self, declaration, attribute):
        result = self._add(declaration, "-a", attribute)

        assert result.exit_code == 2
        assert f"{attribute!r} is not TYPE or TYPE=CAPABILITY_ID" in result.output

    def test_capability_id_may_contain_equals(self, declaration):
        result = self._add(declaration, "-a", f"mytrs:AuditLogging={AUDIT_CAP}?a=b")

        assert result.exit_code == 1
        assert f"'{AUDIT_CAP}?a=b' is not a capability of the TRS" in result.output

    def test_undeclared_capability_type_in_profile(self, tmp_path):
        profile = tmp_path / "trs.jsonld"
        profile.write_text(json.dumps({**PROFILE, "trov:customTerm": []}))

        result = CliRunner().invoke(
            cli,
            [
                "--declaration",
                str(tmp_path / "tro.jsonld"),
                "--profile",
                str(profile),
                "performance",
                "add",
                "-m",
                "Run",
            ],
        )

        assert result.exit_code == 1
        assert "nor one the TRS declares under trov:customTerm" in result.output
