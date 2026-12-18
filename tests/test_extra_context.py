"""Tests for extra vocabulary support in @context."""

import json

import pytest

from tro_utils.models import TransparentResearchObject
from tro_utils.tro_utils import TRO


class TestExtraContext:
    """Tests for extra vocabulary support in @context."""

    def test_extra_context_default_empty(self):
        """TransparentResearchObject.extra_context defaults to an empty dict."""
        tro = TransparentResearchObject()
        assert tro.extra_context == {}

    def test_extra_context_dict_in_jsonld(self):
        """A dict extra_context entry appears in the serialised @context."""
        tro = TransparentResearchObject()
        tro.extra_context = {"ex": "http://example.org/"}
        data = tro.to_jsonld()
        assert data["@context"]["ex"] == "http://example.org/"

    def test_extra_context_multiple_entries(self):
        """Multiple extra_context entries all appear in @context."""
        tro = TransparentResearchObject()
        tro.extra_context = {
            "ex": "http://example.org/",
            "foaf": "http://xmlns.com/foaf/0.1/",
        }
        data = tro.to_jsonld()
        assert data["@context"]["ex"] == "http://example.org/"
        assert data["@context"]["foaf"] == "http://xmlns.com/foaf/0.1/"

    def test_extra_context_base_context_still_present(self):
        """The standard base context keys are always present in @context."""
        tro = TransparentResearchObject()
        tro.extra_context = {"ex": "http://example.org/"}
        data = tro.to_jsonld()
        base = data["@context"]
        assert "trov" in base
        assert "rdf" in base

    def test_extra_context_roundtrip(self, tmp_path):
        """Extra context entries survive a save/load roundtrip."""
        tro = TransparentResearchObject()
        tro.extra_context = {
            "ex": "http://example.org/",
            "foaf": "http://xmlns.com/foaf/0.1/",
        }
        filepath = tmp_path / "tro_with_extra_ctx.jsonld"
        tro.save(str(filepath))

        loaded = TransparentResearchObject.load(str(filepath))
        assert loaded.extra_context["ex"] == "http://example.org/"
        assert loaded.extra_context["foaf"] == "http://xmlns.com/foaf/0.1/"

    def test_extra_context_via_tro_facade(self, tmp_path):
        """TRO facade propagates extra_context to the underlying model."""
        tro_file = tmp_path / "tro.jsonld"
        tro = TRO(
            filepath=str(tro_file),
            extra_context={"ex": "http://example.org/"},
        )
        tro.save()

        with open(tro_file) as f:
            data = json.load(f)
        assert data["@context"]["ex"] == "http://example.org/"

    def test_extra_context_via_tro_facade_extends_existing(self, tmp_path):
        """TRO facade merges extra_context into any context already in the file."""
        tro_file = tmp_path / "tro.jsonld"
        # First save with one extra context entry
        tro = TRO(
            filepath=str(tro_file),
            extra_context={"ex": "http://example.org/"},
        )
        tro.save()

        # Re-open and add a second entry
        tro2 = TRO(
            filepath=str(tro_file),
            extra_context={"foaf": "http://xmlns.com/foaf/0.1/"},
        )
        tro2.save()

        with open(tro_file) as f:
            data = json.load(f)
        assert data["@context"]["ex"] == "http://example.org/"
        assert data["@context"]["foaf"] == "http://xmlns.com/foaf/0.1/"

    @pytest.mark.parametrize("prefix", ["trov", "rdf", "rdfs", "schema"])
    def test_reserved_prefix_cannot_be_rebound(self, tmp_path, prefix):
        """Rebinding trov would save a declaration whose prefix disagrees with
        its trov:vocabularyVersion, which nothing can read back."""
        with pytest.raises(ValueError, match="reserved"):
            TRO(
                filepath=str(tmp_path / "tro.jsonld"),
                extra_context={prefix: "https://w3id.org/trace/trov/0.1#"},
            )

    def test_reserved_prefix_with_its_own_namespace_is_accepted(self, tmp_path):
        TRO(
            filepath=str(tmp_path / "tro.jsonld"),
            extra_context={"trov": "https://w3id.org/trace/trov/0.2#"},
        ).save()

    @pytest.mark.parametrize(
        "term, iri",
        [
            ("tv", "https://w3id.org/trace/trov/0.2#"),
            ("tv", "https://w3id.org/trace/trov/0.1#"),
            ("lim", "trov:limitation"),
            ("lim", {"@id": "https://w3id.org/trace/trov/0.2#limitation"}),
        ],
    )
    def test_no_other_term_stands_for_trov(self, tmp_path, term, iri):
        """tro-utils recognises TROV terms only under trov or in full, so
        tv:limitation would pass every check unread."""
        with pytest.raises(
            ValueError,
            match="rdf, rdfs, schema and trov vocabularies are written under",
        ):
            TRO(filepath=str(tmp_path / "tro.jsonld"), extra_context={term: iri})

    @pytest.mark.parametrize(
        "term, iri",
        [
            ("r", "http://www.w3.org/1999/02/22-rdf-syntax-ns#"),
            ("isA", "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"),
            ("label", "http://www.w3.org/2000/01/rdf-schema#label"),
            ("s", "https://schema.org/"),
            ("s", "http://schema.org/"),
            # Written as compact names, as the reserved prefixes allow.
            ("kind", "rdf:type"),
            ("r", "rdf:"),
            ("s", "schema:"),
            ("tv", "trov:"),
            ("kind", {"@id": "rdf:type"}),
            # Part of a reserved namespace: w3:1999/02/22-rdf-syntax-ns#type
            # would be rdf:type.
            ("w3", "http://www.w3.org/"),
            ("w", "https://w3id.org/trace/"),
            # Through another term of the extra context.
            ("isA", "kind2"),
        ],
    )
    def test_no_other_term_stands_for_a_reserved_vocabulary(self, tmp_path, term, iri):
        """With "r" for rdf, r:type would give a node a second type unseen,
        as tro-utils checks keys as written."""
        extra_context = {term: iri}
        if iri == "kind2":
            extra_context["kind2"] = "ex:kind"
            extra_context["ex"] = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
        with pytest.raises(
            ValueError,
            match="rdf, rdfs, schema and trov vocabularies are written under",
        ):
            TRO(filepath=str(tmp_path / "tro.jsonld"), extra_context=extra_context)

    @pytest.mark.parametrize(
        "term",
        [
            "trov:hasCapability",
            "rdf:type",
            "https://w3id.org/trace/trov/0.2#hasCapability",
            "http://schema.org/name",
        ],
    )
    def test_no_reserved_term_is_redefined(self, tmp_path, term):
        """{"trov:hasCapability": {"@type": "@json"}} would make every
        capability an opaque value that tro-utils still signs as nodes."""
        with pytest.raises(ValueError, match="cannot redefine"):
            TRO(
                filepath=str(tmp_path / "tro.jsonld"),
                extra_context={term: {"@type": "xsd:string"}},
            )

    @pytest.mark.parametrize(
        "definition",
        [
            {"@reverse": "ex:ownedBy"},
            {"@id": "ex:p", "@container": "@list"},
            {"@id": "ex:p", "@type": "@json"},
            {"@id": "ex:p", "@context": {}},
        ],
    )
    def test_term_definition_gives_only_id_and_datatype(self, tmp_path, definition):
        with pytest.raises(ValueError, match="may give only @id and an @type"):
            TRO(
                filepath=str(tmp_path / "tro.jsonld"),
                extra_context={"ex": "https://example.org/", "p": definition},
            )

    @pytest.mark.parametrize(
        "extra_context",
        [
            {"ex": "https://example.org/", "ex:when": {"@type": "xsd:dateTime"}},
            {"ex": "https://example.org/", "url": {"@id": "ex:url", "@type": "@id"}},
        ],
    )
    def test_vendor_terms_and_datatypes_are_accepted(self, tmp_path, extra_context):
        TRO(filepath=str(tmp_path / "tro.jsonld"), extra_context=extra_context).save()

    @pytest.mark.parametrize("iri", ["@type", "@reverse", {"@id": "@type"}])
    def test_no_term_stands_for_a_keyword(self, tmp_path, iri):
        """With "kind" for @type, "kind" would give a node a second type."""
        with pytest.raises(ValueError, match="keywords are written as themselves"):
            TRO(filepath=str(tmp_path / "tro.jsonld"), extra_context={"kind": iri})

    @pytest.mark.parametrize("keyword", ["@vocab", "@language"])
    def test_no_keyword_is_defined(self, tmp_path, keyword):
        """@vocab would give unprefixed keys a meaning no check reads."""
        with pytest.raises(ValueError, match="cannot define the keyword"):
            TRO(
                filepath=str(tmp_path / "tro.jsonld"),
                extra_context={keyword: "https://example.org/"},
            )

    def test_declaration_with_a_base_is_saved_with_it(self, tmp_path):
        """As in the TRACE Specification's complete example: @base only
        resolves relative @id values, and tro-checks allows it."""
        base = "https://trs.wholetale.org/tro/3f2a9c/"
        path = tmp_path / "tro.jsonld"
        TransparentResearchObject().save(path)
        data = json.loads(path.read_text())
        data["@context"]["@base"] = base
        path.write_text(json.dumps(data))

        TransparentResearchObject.load(path).save(path)

        assert json.loads(path.read_text())["@context"]["@base"] == base

    def test_base_is_a_url(self, tmp_path):
        with pytest.raises(ValueError, match="cannot define the keyword '@base'"):
            TRO(
                filepath=str(tmp_path / "tro.jsonld"),
                extra_context={"@base": {"@id": "https://example.org/"}},
            )

    def test_vendor_prefixes_are_accepted(self, tmp_path):
        TRO(
            filepath=str(tmp_path / "tro.jsonld"),
            extra_context={"mytrs": "https://example.org/mytrs#"},
        ).save()

    def test_save_refuses_term_standing_for_trov(self, tmp_path):
        tro = TransparentResearchObject()
        tro.extra_context = {"tv": "https://w3id.org/trace/trov/0.2#"}
        with pytest.raises(
            ValueError,
            match="rdf, rdfs, schema and trov vocabularies are written under",
        ):
            tro.save(str(tmp_path / "tro.jsonld"))

    def test_save_refuses_rebound_reserved_prefix(self, tmp_path):
        tro = TransparentResearchObject()
        tro.extra_context = {"trov": "https://w3id.org/trace/trov/0.1#"}
        with pytest.raises(ValueError, match="reserved"):
            tro.save(str(tmp_path / "tro.jsonld"))

    def test_cli_refuses_rebound_reserved_prefix(self, tmp_path):
        from click.testing import CliRunner

        from tro_utils.cli import cli

        workspace = tmp_path / "w"
        workspace.mkdir()
        (workspace / "a.txt").write_text("a")
        tro_file = tmp_path / "tro.jsonld"

        result = CliRunner().invoke(
            cli,
            [
                "--declaration",
                str(tro_file),
                "--extra-context",
                "trov=https://w3id.org/trace/trov/0.1#",
                "arrangement",
                "add",
                str(workspace),
            ],
        )

        assert result.exit_code == 2
        assert "reserved" in result.output
        assert not tro_file.exists()

    def test_cli_refuses_prefix_standing_for_trov(self, tmp_path):
        from click.testing import CliRunner

        from tro_utils.cli import cli

        workspace = tmp_path / "w"
        workspace.mkdir()
        (workspace / "a.txt").write_text("a")
        tro_file = tmp_path / "tro.jsonld"

        result = CliRunner().invoke(
            cli,
            [
                "--declaration",
                str(tro_file),
                "--extra-context",
                "tv=https://w3id.org/trace/trov/0.2#",
                "arrangement",
                "add",
                str(workspace),
            ],
        )

        assert result.exit_code == 2
        assert (
            "rdf, rdfs, schema and trov vocabularies are written under" in result.output
        )
        assert not tro_file.exists()
