"""Unit tests for TRSCapability and TrustedResearchSystem."""

import datetime

import pytest

from tro_utils.models import TRSCapability, TrustedResearchSystem


class TestTRSCapability:
    """Unit tests for TRSCapability."""

    def test_to_from_jsonld(self):
        cap = TRSCapability(
            "https://example.org/trs/capability/isolation",
            "trov:CanProvideInternetIsolation",
        )
        jld = cap.to_jsonld()
        restored = TRSCapability.from_jsonld(jld)
        assert restored.capability_id == cap.capability_id
        assert restored.capability_type == cap.capability_type


class TestCapabilityExtraKeys:
    """Keys of a capability other than @id and @type are kept as written:
    dropping them would change what a signed declaration says."""

    ENTRY = {
        "@id": "https://trs.example.org/capabilities#internet-isolation",
        "@type": "trov:CanProvideInternetIsolation",
        "rdfs:label": "Internet isolation",
        "rdfs:seeAlso": {"@id": "https://trs.example.org/capabilities"},
    }

    def test_profile_entry_keeps_them(self):
        cap = TRSCapability.from_profile_entry(self.ENTRY)

        assert cap.extra_fields == {
            "rdfs:label": "Internet isolation",
            "rdfs:seeAlso": {"@id": "https://trs.example.org/capabilities"},
        }
        assert cap.to_jsonld() == self.ENTRY

    def test_profile_keeps_them(self):
        trs = TrustedResearchSystem.from_profile(
            {"@id": "https://trs.example.org/", "trov:hasCapability": [self.ENTRY]}
        )
        assert trs.to_jsonld()["trov:hasCapability"] == [self.ENTRY]

    def test_declaration_keeps_them_when_saved_again(self, tmp_path):
        """A declaration written by another tool loses nothing on re-save."""
        import json

        from tro_utils.models import TransparentResearchObject

        tro = TransparentResearchObject(
            trs=TrustedResearchSystem.from_profile(
                {"@id": "https://trs.example.org/", "trov:hasCapability": [self.ENTRY]}
            )
        )
        path = tmp_path / "tro.jsonld"
        tro.save(path)

        TransparentResearchObject.load(path).save(path)

        trs = json.loads(path.read_text())["@graph"][0]["trov:wasAssembledBy"]
        assert trs["trov:hasCapability"] == [self.ENTRY]

    def test_they_cannot_replace_id_or_type(self):
        cap = TRSCapability(
            "https://trs.example.org/cap",
            "trov:CanProvideInternetIsolation",
            extra_fields={"@id": "https://elsewhere.org/", "@type": "ex:Other"},
        )
        assert cap.to_jsonld() == {
            "@id": "https://trs.example.org/cap",
            "@type": "trov:CanProvideInternetIsolation",
        }

    # Each would change what the capability is, or say something about
    # another node, in a declaration tro-utils writes unchecked.
    REFUSED = [
        ("rdf:type", {"@id": "trov:CanRecordInternetAccess"}),
        (
            "http://www.w3.org/1999/02/22-rdf-syntax-ns#type",
            {"@id": "https://w3id.org/trace/trov/0.2#CanRecordInternetAccess"},
        ),
        ("@context", {"trov": "https://elsewhere.example/#"}),
        ("@reverse", {"trov:hasCapability": {"@id": "https://other.example/"}}),
        ("@graph", [{"@id": "ex:node"}]),
        ("trov:hasCapability", {"@id": "https://trs.example.org/cap2"}),
        ("https://w3id.org/trace/trov/0.2#limitation", ["none"]),
    ]

    @pytest.mark.parametrize("key,value", REFUSED)
    def test_profile_refuses_keys_that_change_it(self, key, value):
        with pytest.raises(ValueError, match="cannot carry") as excinfo:
            TRSCapability.from_profile_entry({**self.ENTRY, key: value})
        assert repr(key) in str(excinfo.value)

    @pytest.mark.parametrize("key,value", REFUSED)
    def test_save_refuses_them_from_a_loaded_declaration(self, key, value, tmp_path):
        """A declaration loads with such a key, as loading is permissive,
        but is not written back with it."""
        import json

        from tro_utils.models import TransparentResearchObject

        path = tmp_path / "tro.jsonld"
        TransparentResearchObject(
            trs=TrustedResearchSystem.from_profile(
                {"@id": "https://trs.example.org/", "trov:hasCapability": [self.ENTRY]}
            )
        ).save(path)
        data = json.loads(path.read_text())
        data["@graph"][0]["trov:wasAssembledBy"]["trov:hasCapability"][0][key] = value
        path.write_text(json.dumps(data))

        tro = TransparentResearchObject.load(path)
        assert tro.trs.capabilities[0].extra_fields[key] == value
        with pytest.raises(ValueError, match="cannot carry"):
            tro.save(path)

    def test_other_prefixes_are_allowed(self):
        cap = TRSCapability.from_profile_entry(
            {**self.ENTRY, "schema:url": "https://trs.example.org/isolation"}
        )
        assert cap.extra_fields_problem() is None


class TestOtherNodesExtraKeys:
    """Operating procedures, custom terms and the TRS keep their other keys
    too, under the rule capabilities follow: none may be a JSON-LD keyword,
    rdf:type or a TROV term."""

    TRS_ID = "https://trs.example.org/"
    PROCEDURE = {
        "@id": "https://trs.example.org/run",
        "@type": "trov:OperatingProcedure",
    }
    CUSTOM_TERM = {
        "@id": "mytrs:CanAudit",
        "rdfs:subClassOf": {"@id": "trov:TRSCapabilityType"},
    }

    # (node, key, value); node is where the key goes.
    REFUSED = [
        ("procedure", "rdf:type", {"@id": "trov:TRSCapability"}),
        ("procedure", "@reverse", {"trov:hasCapability": {"@id": "ex:x"}}),
        ("procedure", "trov:hasCapability", {"@id": "ex:cap"}),
        ("custom term", "rdf:type", {"@id": "rdfs:Class"}),
        ("custom term", "@context", {"trov": "https://elsewhere.example/#"}),
        # Another spelling of rdfs:subClassOf: a second superclass.
        (
            "custom term",
            "http://www.w3.org/2000/01/rdf-schema#subClassOf",
            {"@id": "trov:TRPAttributeType"},
        ),
        ("procedure", "http://www.w3.org/2000/01/rdf-schema#label", "Other"),
        ("TRS", "https://schema.org/name", "Other"),
        ("TRS", "http://schema.org/description", "Other"),
        # Within a nested node.
        ("TRS", "schema:owner", {"@id": "arrangement/0", "trov:hasArtifact": []}),
        ("TRS", "schema:owner", [{"@id": "ex:o", "rdf:type": {"@id": "ex:T"}}]),
        ("TRS", "schema:owner", {"@id": "ex:o", "@type": "trov:ResearchArtifact"}),
        ("TRS", "schema:owner", {"@id": "ex:o", "@reverse": {"ex:p": "x"}}),
        ("procedure", "ex:note", {"ex:inner": {"trov:hasCapability": []}}),
        ("procedure", "ex:steps", {"@list": [{"@id": "ex:o", "trov:hasArtifact": []}]}),
        ("procedure", "ex:steps", {"@list": [], "ex:k": 1}),
        ("custom term", "rdfs:label", {"@value": "x", "@reverse": {}}),
        ("custom term", "rdfs:label", {"@value": "x", "@type": {"@id": "ex:D"}}),
        ("custom term", "trov:limitation", ["none"]),
        ("TRS", "rdf:type", {"@id": "trov:TimeStampingAuthority"}),
        ("TRS", "@reverse", {"ex:knows": {"@id": "ex:x"}}),
        ("TRS", "@context", {"trov": "https://elsewhere.example/#"}),
        ("TRS", "trov:hasArtifact", []),
        ("TRS", "trov:url", "https://trs.example.org/"),
    ]

    def _profile(self, node, key, value):
        procedure, term, profile = dict(self.PROCEDURE), dict(self.CUSTOM_TERM), {}
        target = {"procedure": procedure, "custom term": term, "TRS": profile}[node]
        target[key] = value
        return {
            "@id": self.TRS_ID,
            "trov:hasOperatingProcedure": [procedure],
            "trov:customTerm": [term],
            **profile,
        }

    @pytest.mark.parametrize("node,key,value", REFUSED)
    def test_profile_refuses_them(self, node, key, value):
        with pytest.raises(ValueError, match="cannot carry") as excinfo:
            TrustedResearchSystem.from_profile(self._profile(node, key, value))
        assert key in str(excinfo.value)

    @pytest.mark.parametrize(
        "type_",
        [
            "trov:TRSCapability",
            {"@id": "trov:TRSCapability"},
            ["rdfs:Class", {"@id": "ex:C"}],
            [],
            5,
            "",
            "@json",
            "https://w3id.org/trace/trov/0.2#TRSCapability",
        ],
    )
    def test_custom_term_type_must_be_names(self, type_):
        with pytest.raises(ValueError, match="@type must"):
            TrustedResearchSystem.from_profile(
                self._profile("custom term", "@type", type_)
            )

    @pytest.mark.parametrize("node,key,value", REFUSED)
    def test_save_refuses_them_from_a_loaded_declaration(
        self, node, key, value, tmp_path
    ):
        import json

        from tro_utils.models import TransparentResearchObject

        path = tmp_path / "tro.jsonld"
        TransparentResearchObject(
            trs=TrustedResearchSystem.from_profile(self._profile("TRS", "ex:k", 1))
        ).save(path)
        data = json.loads(path.read_text())
        trs = data["@graph"][0]["trov:wasAssembledBy"]
        target = {
            "procedure": trs["trov:hasOperatingProcedure"][0],
            "custom term": trs["trov:customTerm"][0],
            "TRS": trs,
        }[node]
        target[key] = value
        path.write_text(json.dumps(data))

        tro = TransparentResearchObject.load(path)
        with pytest.raises(ValueError, match="cannot carry"):
            tro.save(path)

    @pytest.mark.parametrize(
        "node,key,value",
        [
            ("procedure", "ex:version", "2"),
            ("custom term", "rdfs:label", "Audit logging"),
            ("custom term", "@type", "rdfs:Class"),
            ("custom term", "@type", ["rdfs:Class", "owl:Class"]),
            ("TRS", "schema:url", "https://trs.example.org/"),
            ("TRS", "rdfs:comment", "A TRS"),
            ("TRS", "schema:owner", {"@id": "https://orcid.org/0000-0002-1825-0097"}),
            (
                "TRS",
                "schema:owner",
                {
                    "@id": "https://orcid.org/0000-0002-1825-0097",
                    "@type": "schema:Person",
                    "schema:name": "Jane",
                },
            ),
            ("procedure", "ex:by", {"@id": "https://trs.example.org/"}),
            (
                "TRS",
                "schema:owner",
                {"@type": "schema:Person", "schema:name": "Jane", "schema:url": "x"},
            ),
            ("custom term", "rdfs:label", {"@value": "Audit", "@language": "en"}),
            ("procedure", "ex:note", [{"@value": "Box", "@direction": "ltr"}]),
            ("procedure", "ex:size", {"@value": "1", "@type": "xsd:integer"}),
            ("procedure", "ex:steps", {"@list": [{"@value": "a"}, {"@id": "ex:b"}]}),
            ("TRS", "ex:tags", {"@set": ["a", "b"]}),
        ],
    )
    def test_other_keys_are_allowed(self, node, key, value):
        trs = TrustedResearchSystem.from_profile(self._profile(node, key, value))
        assert trs.extra_fields_problem() is None

    @pytest.mark.parametrize(
        "node,key,value",
        [
            ("TRS", "schema:about", {"@id": TRS_ID, "@type": "ex:T"}),
            (
                "TRS",
                "schema:about",
                {"@id": "https://trs.example.org/run", "@type": "ex:T"},
            ),
            (
                "procedure",
                "ex:k",
                {
                    "ex:in": {
                        "@id": "mytrs:CanAudit",
                        "rdfs:subClassOf": {"@id": "ex:C"},
                    }
                },
            ),
            ("custom term", "ex:k", [{"@id": "trov:TRSCapability", "ex:p": 1}]),
            ("TRS", "ex:k", {"@id": "rdf:type", "rdfs:subPropertyOf": {"@id": "ex:p"}}),
            ("TRS", "ex:k", {"@id": "http://schema.org/Person", "ex:p": 1}),
        ],
    )
    def test_nested_node_may_not_describe_own_nodes_or_vocabularies(
        self, node, key, value
    ):
        with pytest.raises(ValueError, match="describing what they may not") as exc:
            TrustedResearchSystem.from_profile(self._profile(node, key, value))
        assert key in str(exc.value)

    def test_own_node_is_recognised_under_the_extra_context_on_save(self, tmp_path):
        from tro_utils.models import TransparentResearchObject

        trs = TrustedResearchSystem.from_profile(
            self._profile(
                "procedure",
                "ex:k",
                {"@id": "https://trs.example.org/CanAudit", "@type": "ex:T"},
            )
        )
        tro = TransparentResearchObject(
            trs=trs, extra_context={"mytrs": "https://trs.example.org/"}
        )
        with pytest.raises(ValueError, match="describing what they may not"):
            tro.save(tmp_path / "tro.jsonld")

    def test_legacy_keys_get_their_schema_names(self):
        with pytest.raises(
            ValueError,
            match="rename trov:owner -> schema:owner, trov:contact -> schema:email",
        ):
            TrustedResearchSystem.from_profile(
                {"trov:owner": "Someone", "trov:contact": "a@example.org"}
            )

    def test_trov_property_given_twice_is_reported_once(self):
        """Left to trov_fields_problem, which says what is wrong with it."""
        with pytest.raises(ValueError) as excinfo:
            TrustedResearchSystem.from_profile(
                {
                    "trov:disclaimer": "One.",
                    "https://w3id.org/trace/trov/0.2#disclaimer": "Two.",
                }
            )
        assert "given more than once" in str(excinfo.value)
        assert "cannot carry" not in str(excinfo.value)


class TestTRSExtraKeyReports:
    """What a TRS's other keys are reported as, and when."""

    @pytest.mark.parametrize(
        "type_",
        [
            "trov:TrustedResearchSystem",
            ["trov:TrustedResearchSystem", "schema:Organization"],
            "https://w3id.org/trace/trov/0.2#TrustedResearchSystem",
            "https://schema.org/Organization",
            "http://schema.org/Organization",
            [],
        ],
    )
    def test_profile_may_repeat_the_written_type(self, type_):
        trs = TrustedResearchSystem.from_profile({"@type": type_})
        assert trs.to_jsonld()["@type"] == [
            "trov:TrustedResearchSystem",
            "schema:Organization",
        ]

    @pytest.mark.parametrize(
        "type_",
        [
            "trov:TimeStampingAuthority",
            ["trov:TrustedResearchSystem", "ex:Lab"],
            {"@id": "trov:TrustedResearchSystem"},
        ],
    )
    def test_profile_with_another_type_is_refused(self, type_):
        """Dropped without a word before, where rdf:type is refused."""
        with pytest.raises(ValueError, match="@type must be one or both of"):
            TrustedResearchSystem.from_profile({"@type": type_})

    def test_loaded_declaration_with_another_type_is_not_saved(self, tmp_path):
        """Written back as TRS_TYPES, the other type would be lost."""
        import json

        from tro_utils.models import TransparentResearchObject

        path = tmp_path / "tro.jsonld"
        TransparentResearchObject(
            trs=TrustedResearchSystem(trs_id="https://trs.example.org/")
        ).save(path)
        data = json.loads(path.read_text())
        data["@graph"][0]["trov:wasAssembledBy"]["@type"] = [
            "trov:TrustedResearchSystem",
            "schema:Organization",
            "ex:Lab",
        ]
        path.write_text(json.dumps(data))

        tro = TransparentResearchObject.load(path)

        with pytest.raises(ValueError, match="TRS @type must be one or both of"):
            tro.save(path)

    def test_loaded_declaration_with_the_written_type_is_saved(self, tmp_path):
        from tro_utils.models import TransparentResearchObject

        path = tmp_path / "tro.jsonld"
        TransparentResearchObject(
            trs=TrustedResearchSystem(trs_id="https://trs.example.org/")
        ).save(path)
        TransparentResearchObject.load(path).save(path)

    @pytest.mark.parametrize(
        "key", ["trov:publicKey", "https://w3id.org/trace/trov/0.2#publicKey"]
    )
    def test_null_trov_property_is_not_an_undefined_term(self, key):
        """to_jsonld() drops it, and it is the TRS's own property."""
        trs = TrustedResearchSystem.from_profile({"@id": "https://trs.example.org/"})
        trs.extra_fields[key] = None
        assert trs.extra_fields_problem() is None

    @pytest.mark.parametrize(
        "key",
        [
            "https://w3id.org/trace/trov/0.2#url",
            "https://w3id.org/trace/trov/0.1#url",
        ],
    )
    def test_legacy_key_in_full_gets_its_hint(self, key):
        with pytest.raises(ValueError, match=f"rename {key} -> schema:url"):
            TrustedResearchSystem.from_profile({key: "https://trs.example.org/"})

    def test_profile_reports_every_problem_at_once(self):
        with pytest.raises(ValueError) as excinfo:
            TrustedResearchSystem.from_profile(
                {
                    "@type": "ex:Lab",
                    "trov:disclaimer": "",
                    "rdf:type": {"@id": "ex:Lab"},
                }
            )
        message = str(excinfo.value)
        assert "@type must be" in message
        assert "trov:disclaimer must be" in message
        assert "cannot carry: ['rdf:type']" in message

    def test_profile_reports_entry_problems_with_the_rest(self):
        """A bad capability, procedure or custom term no longer stops the
        TRS-level checks, and each reports all its problems."""
        with pytest.raises(ValueError) as excinfo:
            TrustedResearchSystem.from_profile(
                {
                    "@id": "https://trs.example.org/",
                    "trov:hasCapability": [
                        {"@type": "trov:CanFly", "rdf:type": {"@id": "ex:T"}}
                    ],
                    "trov:hasOperatingProcedure": [
                        {"@id": "trov:run", "rdfs:label": ["a", "b"]}
                    ],
                    "trov:customTerm": [{"@id": "trov:X"}],
                    "rdf:type": {"@id": "ex:Lab"},
                }
            )
        message = str(excinfo.value)
        for part in (
            "'trov:CanFly' is not a capability type",
            "needs an @id",
            "Capability None has keys it cannot carry: ['rdf:type']",
            "rdfs:label must be one string",
            "operating procedure 'trov:run': ",
            "custom term 'trov:X': @id must be",
            "rdfs:subClassOf must be one reference",
            "TRS profile has keys it cannot carry: ['rdf:type']",
        ):
            assert part in message, part

    def test_save_reports_every_problem_at_once(self, tmp_path):
        from tro_utils.models import TransparentResearchObject

        tro = TransparentResearchObject(
            trs=TrustedResearchSystem(trs_id="https://trs.example.org/")
        )
        tro.trs.disclaimer = ""
        tro.trs.extra_fields["rdf:type"] = {"@id": "ex:Lab"}

        with pytest.raises(ValueError) as excinfo:
            tro.save(tmp_path / "tro.jsonld")

        assert "trov:disclaimer must be" in str(excinfo.value)
        assert "cannot carry: ['rdf:type']" in str(excinfo.value)


class TestTrustedResearchSystem:
    """Unit tests for TrustedResearchSystem."""

    def test_from_profile_typed_schema_fields(self):
        """schema:name and schema:description become typed fields."""
        trs = TrustedResearchSystem.from_profile(
            {
                "@id": "https://example.org/trs",
                "schema:name": "My TRS",
                "schema:description": "A system",
            }
        )
        assert trs.name == "My TRS"
        assert trs.description == "A system"
        # Typed, so not duplicated into extra_fields.
        assert "schema:name" not in trs.extra_fields

    def test_from_profile_preserves_extra_fields(self):
        """Everything not typed is carried through verbatim.

        That covers the rest of the schema.org description of the
        organization as well as vendor-specific keys.
        """
        profile = {
            "schema:name": "My TRS",
            "schema:url": "https://example.org/trs",
            "schema:email": "admin@example.org",
            "schema:owner": {
                "@type": "schema:Person",
                "schema:name": "Some Operator",
            },
            "trov:hasCapability": [
                {
                    "@id": "https://example.org/trs/capability/isolation",
                    "@type": "trov:CanProvideInternetIsolation",
                }
            ],
            "trov:publicKey": None,
            "ex:custom": "value",
        }
        trs = TrustedResearchSystem.from_profile(profile)
        assert trs.extra_fields.get("schema:url") == "https://example.org/trs"
        assert trs.extra_fields.get("schema:email") == "admin@example.org"
        assert trs.extra_fields["schema:owner"]["schema:name"] == "Some Operator"
        assert trs.extra_fields.get("ex:custom") == "value"
        assert len(trs.capabilities) == 1

    def test_to_jsonld_includes_extra_fields(self):
        trs = TrustedResearchSystem(
            trs_id="https://example.org/trs",
            extra_fields={"schema:url": "https://example.org/", "ex:custom": "bar"},
        )
        jld = trs.to_jsonld()
        assert jld["schema:url"] == "https://example.org/"
        assert jld["ex:custom"] == "bar"

    def test_to_jsonld_describes_an_organization(self):
        """The TRS node is typed as an organization, which is what makes the
        schema.org properties above the right way to describe it."""
        jld = TrustedResearchSystem(
            trs_id="https://example.org/trs", name="My TRS"
        ).to_jsonld()
        assert "schema:Organization" in jld["@type"]
        assert jld["schema:name"] == "My TRS"

    def test_from_to_jsonld_roundtrip(self):
        trs = TrustedResearchSystem(
            trs_id="https://example.org/trs",
            name="Test TRS",
            description="desc",
            capabilities=[
                TRSCapability(
                    "https://example.org/trs/capability/isolation",
                    "trov:CanProvideInternetIsolation",
                )
            ],
            extra_fields={"schema:url": "https://example.org/"},
        )
        jld = trs.to_jsonld()
        restored = TrustedResearchSystem.from_jsonld(jld)
        assert restored.trs_id == trs.trs_id
        assert restored.name == trs.name
        assert len(restored.capabilities) == 1
        assert restored.extra_fields.get("schema:url") == "https://example.org/"


class TestProfileCapabilityTypes:
    """A profile's capabilities are checked as it is loaded, before any
    arrangement is hashed."""

    @pytest.mark.parametrize(
        "capability_type",
        [
            "trov:CanDetectInternetAccess",
            "https://w3id.org/trace/trov/0.2#CanDetectInternetAccess",
            "https://w3id.org/trace/trov/0.1#CanProvideInternetIsolation",
        ],
    )
    def test_undefined_trov_capability_is_refused(self, capability_type):
        with pytest.raises(ValueError, match="not a capability type TROV 0.2"):
            TRSCapability.from_profile_entry(
                {"@id": "https://trs.example.org/cap", "@type": capability_type}
            )

    @pytest.mark.parametrize(
        "capability_type",
        [
            "trov:CanProvideInternetIsolation",
            "https://w3id.org/trace/trov/0.2#CanProvideInternetIsolation",
            "mytrs:CanProvideAuditLogging",
        ],
    )
    def test_defined_or_custom_capability_is_accepted(self, capability_type):
        TRSCapability.from_profile_entry(
            {"@id": "https://trs.example.org/cap", "@type": capability_type}
        )

    @pytest.mark.parametrize(
        "load, error",
        [("from_profile_entry", ValueError), ("from_jsonld", RuntimeError)],
    )
    @pytest.mark.parametrize("type_", [["trov:CanRecordInternetAccess"], None])
    def test_capability_has_one_type(self, load, error, type_):
        """TROV gives a capability one @type, a string."""
        entry = {"@id": "https://trs.example.org/net"}
        if type_ is not None:
            entry["@type"] = type_
        with pytest.raises(error, match="has one @type, a string"):
            getattr(TRSCapability, load)(entry)

    @pytest.mark.parametrize("load", ["from_profile_entry", "from_jsonld"])
    def test_type_is_kept_as_written(self, load):
        """A full IRI is written back as it was; lookups compact it."""
        written = "https://w3id.org/trace/trov/0.2#CanRecordInternetAccess"
        cap = getattr(TRSCapability, load)(
            {"@id": "https://trs.example.org/net", "@type": written}
        )
        assert cap.capability_type == written
        assert cap.to_jsonld()["@type"] == written

    def test_tro_with_undefined_capability_profile_fails_early(self, tmp_path):
        import json

        from tro_utils.tro_utils import TRO

        profile = tmp_path / "trs.jsonld"
        profile.write_text(
            json.dumps(
                {
                    "@id": "https://trs.example.org/",
                    "trov:hasCapability": [{"@type": "trov:CanDetectInternetAccess"}],
                }
            )
        )
        with pytest.raises(ValueError, match="CanDetectInternetAccess"):
            TRO(filepath=str(tmp_path / "tro.jsonld"), profile=str(profile))


TROV = "https://w3id.org/trace/trov/0.2#"
TROV_0_1 = "https://w3id.org/trace/trov/0.1#"
ISOLATION_ID = "https://trs.example.org/capability/internet-isolation"
ISOLATION = {"@id": ISOLATION_ID, "@type": "trov:CanProvideInternetIsolation"}
RUN = {"@id": "https://trs.example.org/run"}


class TestTROVKeySpellings:
    """Every TROV property of a TRS is read under its trov: name or in full,
    but not both, and not under another TROV version."""

    @pytest.mark.parametrize(
        "term, value, field, expected",
        [
            ("hasCapability", [ISOLATION], "capabilities", 1),
            ("hasOperatingProcedure", [RUN], "procedures", 1),
            ("publicKey", "KEY", "public_key", "KEY"),
        ],
    )
    def test_full_iri_profile_key_read(self, term, value, field, expected):
        trs = TrustedResearchSystem.from_profile({TROV + term: value})

        got = getattr(trs, field)
        assert (len(got) if isinstance(got, list) else got) == expected
        assert trs.extra_fields == {}
        written = trs.to_jsonld()
        assert "trov:" + term in written
        assert TROV + term not in written

    def test_full_iri_capability_is_checked(self):
        with pytest.raises(ValueError, match="not a capability type TROV"):
            TrustedResearchSystem.from_profile(
                {TROV + "hasCapability": [{"@type": "trov:CanFly"}]}
            )

    @pytest.mark.parametrize(
        "term, value",
        [
            ("hasCapability", [ISOLATION]),
            ("hasOperatingProcedure", [RUN]),
            ("publicKey", "KEY"),
        ],
    )
    def test_both_spellings_refused_in_profile(self, term, value):
        with pytest.raises(ValueError, match=f"trov:{term} is given more than once"):
            TrustedResearchSystem.from_profile(
                {"trov:" + term: value, TROV + term: value}
            )

    @pytest.mark.parametrize("term", ["hasCapability", "hasOperatingProcedure"])
    def test_other_trov_version_refused_in_profile(self, term):
        with pytest.raises(ValueError, match="is not a term of TROV 0.2"):
            TrustedResearchSystem.from_profile({TROV_0_1 + term: []})

    @pytest.mark.parametrize("other", [TROV, TROV_0_1])
    def test_declaration_loads_but_is_not_saved(self, tmp_path, other):
        from tro_utils.models import TransparentResearchObject

        tro = TransparentResearchObject(
            trs=TrustedResearchSystem.from_profile(
                {"@id": "https://trs.example.org/", "trov:hasCapability": [ISOLATION]}
            )
        )
        data = tro.to_jsonld()
        trs = data["@graph"][0]["trov:wasAssembledBy"]
        trs[other + "hasCapability"] = trs["trov:hasCapability"]

        loaded = TransparentResearchObject.from_jsonld(data)

        assert other + "hasCapability" in loaded.trs.extra_fields
        with pytest.raises(ValueError, match="trov:hasCapability|TROV 0.2"):
            loaded.save(tmp_path / "tro.jsonld")

    def test_capability_in_extra_fields_not_saved(self, tmp_path):
        from tro_utils.models import TransparentResearchObject

        tro = TransparentResearchObject(
            trs=TrustedResearchSystem(trs_id="https://trs.example.org/")
        )
        tro.trs.extra_fields[TROV + "hasCapability"] = [ISOLATION]

        with pytest.raises(ValueError, match="set TrustedResearchSystem.capabilities"):
            tro.save(tmp_path / "tro.jsonld")

    def test_null_key_dropped(self):
        trs = TrustedResearchSystem.from_profile(
            {"trov:hasCapability": None, TROV + "hasCapability": [ISOLATION]}
        )

        assert len(trs.capabilities) == 1
        assert trs.extra_fields == {}

    def test_single_capability_need_not_be_in_an_array(self):
        trs = TrustedResearchSystem.from_profile({"trov:hasCapability": ISOLATION})

        assert [c.capability_type for c in trs.capabilities] == [
            "trov:CanProvideInternetIsolation"
        ]

    def test_null_extra_field_does_not_override_capabilities(self):
        trs = TrustedResearchSystem(
            trs_id="https://trs.example.org/",
            capabilities=[TRSCapability.from_profile_entry(ISOLATION)],
        )
        trs.extra_fields["trov:hasCapability"] = None
        trs.extra_fields["trov:hasOperatingProcedure"] = None

        written = trs.to_jsonld()

        assert written["trov:hasCapability"] == [ISOLATION]
        assert "trov:hasOperatingProcedure" not in written

    def test_capability_given_twice_reported_before_warrants(self, tmp_path):
        from tro_utils.models import TransparentResearchObject

        tro = TransparentResearchObject(
            trs=TrustedResearchSystem.from_profile(
                {"@id": "https://trs.example.org/", "trov:hasCapability": [ISOLATION]}
            )
        )
        tro.add_performance(
            start_time=datetime.datetime(2024, 1, 1),
            end_time=datetime.datetime(2024, 1, 2),
            attrs=["trov:InternetIsolation"],
        )
        data = tro.to_jsonld()
        trs = data["@graph"][0]["trov:wasAssembledBy"]
        trs[TROV + "hasCapability"] = trs["trov:hasCapability"]
        loaded = TransparentResearchObject.from_jsonld(data)

        with pytest.raises(ValueError, match="trov:hasCapability is given more"):
            loaded.save(tmp_path / "tro.jsonld")
        with pytest.raises(ValueError, match="trov:hasCapability is given more"):
            loaded.add_performance(
                start_time=datetime.datetime(2024, 1, 1),
                end_time=datetime.datetime(2024, 1, 2),
                attrs=["trov:InternetIsolation"],
            )

    def test_bare_capability_loads_but_is_not_saved(self, tmp_path):
        from tro_utils.models import TransparentResearchObject

        tro = TransparentResearchObject(
            trs=TrustedResearchSystem(trs_id="https://trs.example.org/")
        )
        data = tro.to_jsonld()
        data["@graph"][0]["trov:wasAssembledBy"][
            "trov:hasCapability"
        ] = "trov:CanProvideInternetIsolation"

        loaded = TransparentResearchObject.from_jsonld(data)

        assert loaded.trs.unreadable_capabilities == [
            "trov:CanProvideInternetIsolation"
        ]
        assert loaded.trs.to_jsonld()["trov:hasCapability"] == [
            "trov:CanProvideInternetIsolation"
        ]
        with pytest.raises(ValueError, match="is not a node"):
            loaded.save(tmp_path / "tro.jsonld")

    def test_capability_without_id_loads_but_is_not_saved(self, tmp_path):
        from tro_utils.models import TransparentResearchObject

        tro = TransparentResearchObject(
            trs=TrustedResearchSystem(trs_id="https://trs.example.org/")
        )
        data = tro.to_jsonld()
        data["@graph"][0]["trov:wasAssembledBy"]["trov:hasCapability"] = [
            {"@type": "trov:CanExcludeInputs"}
        ]

        loaded = TransparentResearchObject.from_jsonld(data)

        assert loaded.trs.capabilities[0].capability_id is None
        with pytest.raises(ValueError, match="must be an absolute IRI"):
            loaded.save(tmp_path / "tro.jsonld")

    def test_capability_id_shared_by_two_types_is_refused(self):
        with pytest.raises(
            ValueError,
            match="declares capability 'https://trs.example.org/cap' more than once",
        ):
            TrustedResearchSystem.from_profile(
                {
                    "@id": "https://trs.example.org/",
                    "trov:hasCapability": [
                        {
                            "@id": "https://trs.example.org/cap",
                            "@type": "trov:CanExcludeInputs",
                        },
                        {
                            "@id": "https://trs.example.org/cap",
                            "@type": "trov:CanEnsureCodeIncludedInTROPackage",
                        },
                    ],
                }
            )

    def test_capability_id_shared_by_two_types_loads_but_is_not_saved(self, tmp_path):
        from tro_utils.models import TransparentResearchObject

        tro = TransparentResearchObject(
            trs=TrustedResearchSystem(trs_id="https://trs.example.org/")
        )
        data = tro.to_jsonld()
        data["@graph"][0]["trov:wasAssembledBy"]["trov:hasCapability"] = [
            {"@id": "https://trs.example.org/cap", "@type": "trov:CanExcludeInputs"},
            {
                "@id": "https://trs.example.org/cap",
                "@type": "trov:CanEnsureCodeIncludedInTROPackage",
            },
        ]

        loaded = TransparentResearchObject.from_jsonld(data)

        assert len(loaded.trs.capabilities) == 2
        with pytest.raises(ValueError, match="more than once"):
            loaded.save(tmp_path / "tro.jsonld")

    def test_capability_given_twice_reported_by_add_attribute(self):
        from tro_utils.models import TransparentResearchObject

        tro = TransparentResearchObject(
            trs=TrustedResearchSystem.from_profile(
                {
                    "@id": "https://trs.example.org/",
                    "trov:hasCapability": [
                        {
                            "@id": "https://trs.example.org/capability/code",
                            "@type": "trov:CanEnsureCodeIncludedInTROPackage",
                        }
                    ],
                }
            )
        )
        data = tro.to_jsonld()
        trs = data["@graph"][0]["trov:wasAssembledBy"]
        trs[TROV + "hasCapability"] = trs["trov:hasCapability"]
        loaded = TransparentResearchObject.from_jsonld(data)

        with pytest.raises(ValueError, match="trov:hasCapability is given more"):
            loaded.add_attribute("trov:CodeIncludedInTROPackage")

    def test_bare_capability_refused_in_profile(self):
        with pytest.raises(ValueError, match="TRS profile capability is a node"):
            TrustedResearchSystem.from_profile(
                {"trov:hasCapability": "trov:CanProvideInternetIsolation"}
            )
