"""Unit tests for the root TransparentResearchObject model."""

import datetime

import pytest

from tro_utils import TROAttributeType
from tro_utils.models import (
    CustomTerm,
    TimeStampingAuthority,
    TransparentResearchObject,
    TRSCapability,
    TrustedResearchSystem,
)
from tro_utils.models.tro import GPG_SIGNING


class TestTransparentResearchObject:
    """Unit tests for the root TransparentResearchObject model."""

    def _make_tro(self):
        return TransparentResearchObject(
            name="Test TRO",
            description="A test",
            creator="Tester",
        )

    def test_to_jsonld_structure(self):
        tro = self._make_tro()
        jld = tro.to_jsonld()
        assert "@context" in jld
        assert "@graph" in jld
        graph = jld["@graph"][0]
        assert graph["schema:name"] == "Test TRO"
        assert "trov:TransparentResearchObject" in graph["@type"]
        assert "trov:hasComposition" in graph
        assert "trov:hasArrangement" in graph
        assert "trov:hasPerformance" in graph

    def test_from_jsonld_roundtrip(self):
        tro = self._make_tro()
        jld = tro.to_jsonld()
        restored = TransparentResearchObject.from_jsonld(jld)
        assert restored.name == tro.name
        assert restored.description == tro.description
        assert restored.creator == tro.creator

    def test_date_created_default_is_aware(self):
        tro = self._make_tro()
        assert tro.date_created.tzinfo is not None
        assert (
            datetime.datetime.fromisoformat(
                tro.to_jsonld()["@graph"][0]["schema:dateCreated"]
            ).tzinfo
            is not None
        )

    def test_naive_date_created_becomes_aware(self):
        naive = datetime.datetime(2024, 6, 1, 10, 0)
        tro = TransparentResearchObject(date_created=naive)
        assert tro.date_created == naive.astimezone()
        assert tro.date_created.tzinfo is not None

    def test_offsetless_date_created_parsed_as_aware(self):
        """Legacy declarations written without an offset load as local time."""
        tro = self._make_tro()
        jld = tro.to_jsonld()
        jld["@graph"][0]["schema:dateCreated"] = "2026-03-27T13:37:05.646960"
        restored = TransparentResearchObject.from_jsonld(jld)
        assert (
            restored.date_created
            == datetime.datetime(2026, 3, 27, 13, 37, 5, 646960).astimezone()
        )

    def test_date_created_offset_preserved(self):
        tz = datetime.timezone(datetime.timedelta(hours=9))
        tro = TransparentResearchObject(
            date_created=datetime.datetime(2024, 6, 1, 10, 0, tzinfo=tz)
        )
        graph = tro.to_jsonld()["@graph"][0]
        assert graph["schema:dateCreated"] == "2024-06-01T10:00:00+09:00"
        restored = TransparentResearchObject.from_jsonld(tro.to_jsonld())
        assert restored.date_created.utcoffset() == datetime.timedelta(hours=9)

    def test_from_jsonld_old_vocab_raises(self):
        jld = {
            "@context": [{}],
            "@graph": [
                {
                    "@id": "tro",
                    "trov:vocabularyVersion": "0.0.1",
                    "trov:wasAssembledBy": {"trov:hasCapability": []},
                    "trov:hasArrangement": [],
                    "trov:hasComposition": {
                        "@id": "composition/1",
                        "trov:hasArtifact": [],
                    },
                    "trov:hasPerformance": [],
                    "trov:hasAttribute": [],
                }
            ],
        }
        with pytest.raises(RuntimeError, match=r"tro-utils < 0\.3\.0"):
            TransparentResearchObject.from_jsonld(jld)

    def test_from_jsonld_trov_0_1_raises(self):
        """A TROV 0.1 declaration is checked with the release that made it."""
        jld = self._make_tro().to_jsonld()
        jld["@context"]["trov"] = "https://w3id.org/trace/trov/0.1#"
        jld["@graph"][0]["trov:vocabularyVersion"] = "0.1"

        with pytest.raises(RuntimeError, match=r"tro-utils < 0\.8\.0"):
            TransparentResearchObject.from_jsonld(jld)

    def test_to_jsonld_declares_trov_0_2(self):
        out = self._make_tro().to_jsonld()
        assert out["@context"]["trov"] == "https://w3id.org/trace/trov/0.2#"
        assert out["@graph"][0]["trov:vocabularyVersion"] == "0.2"

    def test_from_jsonld_newer_vocab_raises(self):
        jld = self._make_tro().to_jsonld()
        jld["@context"]["trov"] = "https://w3id.org/trace/trov/0.3#"
        jld["@graph"][0]["trov:vocabularyVersion"] = "0.3"

        with pytest.raises(RuntimeError, match="newer version"):
            TransparentResearchObject.from_jsonld(jld)

    @pytest.mark.parametrize(
        "namespace",
        [
            "https://w3id.org/trace/trov/0.1#",
            "https://example.org/not-trov#",
            None,
        ],
    )
    def test_from_jsonld_namespace_must_match_version(self, namespace):
        jld = self._make_tro().to_jsonld()
        if namespace is None:
            del jld["@context"]["trov"]
        else:
            jld["@context"]["trov"] = namespace

        with pytest.raises(RuntimeError, match="trov prefix"):
            TransparentResearchObject.from_jsonld(jld)

    @pytest.mark.parametrize(
        "where",
        ["capability", "performance attribute", "TRO attribute"],
    )
    def test_save_refuses_undefined_trov_types(self, tmp_path, where):
        """Terms tro-utils used to write, which TROV never defined, load but
        are not saved as if they were TROV 0.2."""
        jld = self._make_tro().to_jsonld()
        graph = jld["@graph"][0]
        trs_id = graph["trov:wasAssembledBy"]["@id"]
        if where == "capability":
            graph["trov:wasAssembledBy"]["trov:hasCapability"] = [
                {
                    "@id": "https://trs.example.org/capability/detection",
                    "@type": "trov:CanDetectInternetAccess",
                }
            ]
        elif where == "performance attribute":
            graph["trov:hasPerformance"] = [
                {
                    "@id": "trp/0",
                    "trov:wasConductedBy": {"@id": trs_id},
                    "trov:hasPerformanceAttribute": [
                        {
                            "@id": "trp/0/attribute/0",
                            "@type": "trov:InputsExcluded",
                            "trov:warrantedBy": {
                                "@id": "https://trs.example.org/capability/excl"
                            },
                        }
                    ],
                }
            ]
        else:
            graph["trov:hasAttribute"] = [
                {
                    "@id": "tro/attribute/0",
                    "@type": "trov:InternetIsolation",
                    "trov:warrantedBy": {"@id": "trp/0/attribute/0"},
                }
            ]

        tro = TransparentResearchObject.from_jsonld(jld)

        with pytest.raises(ValueError, match=f"not a {where} type TROV 0.2 defines"):
            tro.save(tmp_path / "tro.jsonld")

    @pytest.mark.parametrize(
        "attribute_type",
        [
            "trov:InputsExcluded",
            "https://w3id.org/trace/trov/0.2#InputsExcluded",
        ],
    )
    def test_save_refuses_undefined_types_in_any_form(self, tmp_path, attribute_type):
        """A full IRI is checked like a trov: name."""
        jld = self._make_tro().to_jsonld()
        graph = jld["@graph"][0]
        graph["trov:hasPerformance"] = [
            {
                "@id": "trp/0",
                "trov:wasConductedBy": {"@id": graph["trov:wasAssembledBy"]["@id"]},
                "trov:hasPerformanceAttribute": [
                    {
                        "@id": "trp/0/attribute/0",
                        "@type": attribute_type,
                        "trov:warrantedBy": {
                            "@id": "https://trs.example.org/capability/excl"
                        },
                    }
                ],
            }
        ]
        tro = TransparentResearchObject.from_jsonld(jld)

        with pytest.raises(ValueError, match="not a performance attribute type"):
            tro.save(tmp_path / "tro.jsonld")

    def test_from_jsonld_version_written_in_full(self):
        """'0.2.0' is TROV 0.2, whose namespace is .../0.2#."""
        jld = self._make_tro().to_jsonld()
        jld["@graph"][0]["trov:vocabularyVersion"] = "0.2.0"

        TransparentResearchObject.from_jsonld(jld)

    @pytest.mark.parametrize("version", ["draft", 0.2, {"@value": "0.2"}])
    def test_from_jsonld_malformed_version_raises(self, version):
        """Reported as an unreadable declaration, not with a traceback."""
        jld = self._make_tro().to_jsonld()
        jld["@graph"][0]["trov:vocabularyVersion"] = version

        with pytest.raises(RuntimeError, match="must be a string"):
            TransparentResearchObject.from_jsonld(jld)

    @pytest.mark.parametrize(
        "capability_type",
        [
            "trov:CanRecordInternetAccess",
            "https://w3id.org/trace/trov/0.2#CanRecordInternetAccess",
        ],
    )
    def test_add_performance_with_capability_in_any_form(self, capability_type):
        """A capability typed by a full IRI warrants the attribute its TROV
        type warrants."""
        tro = self._make_tro()
        tro.trs = TrustedResearchSystem(
            trs_id="https://trs.example.org/",
            capabilities=[
                TRSCapability.from_profile_entry(
                    {"@id": "https://trs.example.org/net", "@type": capability_type}
                )
            ],
        )

        trp = tro.add_performance(
            start_time=datetime.datetime(
                2024, 1, 1, 10, 0, tzinfo=datetime.timezone.utc
            ),
            end_time=datetime.datetime(2024, 1, 1, 11, 0, tzinfo=datetime.timezone.utc),
            attrs=["trov:InternetAccessRecording"],
        )

        assert trp.attributes[0].warranted_by_id == "https://trs.example.org/net"

    def test_save_accepts_declared_custom_types(self, tmp_path):
        """Types under the TRS's own prefix are not TROV's to check, once
        the TRS declares them under trov:customTerm."""
        tro = self._make_tro()
        tro.trs.capabilities = [
            TRSCapability(
                capability_id="https://trs.example.org/audit",
                capability_type="mytrs:CanProvideAuditLogging",
            )
        ]
        tro.trs.custom_terms = [
            CustomTerm(
                "mytrs:CanProvideAuditLogging", {"@id": "trov:TRSCapabilityType"}
            )
        ]
        tro.trs.trs_id = "https://trs.example.org/"
        tro.save(tmp_path / "tro.jsonld")

    @pytest.mark.parametrize(
        "attr", [TROAttributeType.CODE_INCLUDED, "trov:CodeIncludedInTROPackage"]
    )
    def test_add_performance_refuses_tro_attribute(self, attr):
        tro = self._make_tro()
        with pytest.raises(ValueError, match="not a performance attribute type"):
            tro.add_performance(
                start_time=datetime.datetime(
                    2024, 1, 1, 10, 0, tzinfo=datetime.timezone.utc
                ),
                end_time=datetime.datetime(
                    2024, 1, 1, 11, 0, tzinfo=datetime.timezone.utc
                ),
                attrs=[attr],
            )
        assert tro.performances == []

    def test_add_arrangement_updates_composition(self, tmp_path):
        d = tmp_path / "workdir"
        d.mkdir()
        (d / "a.txt").write_text("alpha")
        (d / "b.txt").write_text("beta")

        tro = self._make_tro()
        arr = tro.add_arrangement(str(d), comment="snap1")

        assert len(tro.arrangements) == 1
        assert len(tro.composition.artifacts) == 2
        assert arr.arrangement_id == "arrangement/0"

    def test_add_performance_validates_arrangements(self):
        tro = self._make_tro()
        with pytest.raises(ValueError, match="does not exist"):
            tro.add_performance(
                start_time=datetime.datetime.now(),
                end_time=datetime.datetime.now(),
                accessed_arrangement="arrangement/99",
                modified_arrangement="arrangement/0",
            )

    def test_save_load_roundtrip(self, tmp_path):
        tro = self._make_tro()
        filepath = tmp_path / "test.jsonld"
        tro.save(str(filepath))
        assert filepath.exists()
        restored = TransparentResearchObject.load(str(filepath))
        assert restored.name == tro.name
        assert restored.creator == tro.creator

    def test_tsa_roundtrip(self):
        tro = self._make_tro()
        tro.tsa = TimeStampingAuthority(
            tsa_id="tsa", public_key="-----BEGIN PUBLIC KEY-----"
        )
        jld = tro.to_jsonld()
        restored = TransparentResearchObject.from_jsonld(jld)
        assert restored.tsa is not None
        assert restored.tsa.public_key == "-----BEGIN PUBLIC KEY-----"

    def test_signing_mechanism_absent_until_signed(self):
        graph = self._make_tro().to_jsonld()["@graph"][0]
        assert "trov:signingMechanism" not in graph

    def test_signing_mechanism_is_a_reference(self):
        """TROV predefines the mechanisms, so one is named by its @id."""
        tro = self._make_tro()
        tro.signing_mechanism = GPG_SIGNING
        graph = tro.to_jsonld()["@graph"][0]
        assert graph["trov:signingMechanism"] == {"@id": "trov:GPGSigning"}

    def test_signing_mechanism_roundtrip(self):
        """Loading and saving a signed TRO again keeps its signing mechanism."""
        tro = self._make_tro()
        tro.signing_mechanism = GPG_SIGNING
        restored = TransparentResearchObject.from_jsonld(tro.to_jsonld())
        assert restored.signing_mechanism == GPG_SIGNING
        assert restored.to_jsonld() == tro.to_jsonld()

    def test_signing_mechanism_as_bare_term_loads(self):
        jld = self._make_tro().to_jsonld()
        jld["@graph"][0]["trov:signingMechanism"] = "trov:GPGSigning"
        restored = TransparentResearchObject.from_jsonld(jld)
        assert restored.signing_mechanism == GPG_SIGNING

    def test_signing_mechanism_in_a_list_loads(self):
        """A one-element list is valid JSON-LD for a single value."""
        jld = self._make_tro().to_jsonld()
        jld["@graph"][0]["trov:signingMechanism"] = [{"@id": "trov:GPGSigning"}]
        restored = TransparentResearchObject.from_jsonld(jld)
        assert restored.signing_mechanism == GPG_SIGNING
        graph = restored.to_jsonld()["@graph"][0]
        assert graph["trov:signingMechanism"] == {"@id": "trov:GPGSigning"}

    def test_full_workflow_roundtrip(self, tmp_path):
        d = tmp_path / "workdir"
        d.mkdir()
        (d / "input.csv").write_text("a,b\n1,2\n")
        (d / "script.py").write_text("print('hello')\n")

        tro = TransparentResearchObject(
            name="Full Workflow Test",
            trs=TrustedResearchSystem(
                trs_id="https://example.org/trs",
                capabilities=[
                    TRSCapability(
                        "https://example.org/trs/capability/isolation",
                        "trov:CanProvideInternetIsolation",
                    )
                ],
            ),
        )

        tro.add_arrangement(str(d), comment="before")
        (d / "output.txt").write_text("result\n")
        tro.add_arrangement(str(d), comment="after")

        tro.add_performance(
            start_time=datetime.datetime(2024, 6, 1, 10, 0),
            end_time=datetime.datetime(2024, 6, 1, 11, 0),
            comment="run script",
            accessed_arrangement="arrangement/0",
            modified_arrangement="arrangement/1",
            attrs=["trov:InternetIsolation"],
        )

        filepath = tmp_path / "workflow.jsonld"
        tro.save(str(filepath))
        restored = TransparentResearchObject.load(str(filepath))

        assert len(restored.arrangements) == 2
        assert len(restored.performances) == 1
        assert restored.performances[0].comment == "run script"
        assert len(restored.performances[0].attributes) == 1
