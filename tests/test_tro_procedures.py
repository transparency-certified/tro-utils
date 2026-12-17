"""Tests for TRS operating procedures and a performance's procedure and command."""

import datetime
import json
import pathlib

import pytest
from click.testing import CliRunner

import tro_utils
from tro_utils.cli import cli
from tro_utils.models import TransparentResearchObject, TrustedResearchSystem
from tro_utils.models.trs import OperatingProcedure
from tro_utils.tro_utils import (
    TRO,
    _code_span,
    _link_target,
    _markdown_text,
    _table_cell,
)

TRS_ID = "https://trs.example.org/"
TROV = "https://w3id.org/trace/trov/0.2#"
TROV_0_1 = "https://w3id.org/trace/trov/0.1#"
RUN = "https://trs.example.org/isolated-container-run"
DOCS = "https://docs.example.org/procedures/container-run"
# RUN as the report shows it, every punctuation character escaped.
RUN_MD = "https\\:\\/\\/trs\\.example\\.org\\/isolated\\-container\\-run"
UTC = datetime.timezone.utc
START = datetime.datetime(2024, 1, 1, 10, 0, tzinfo=UTC)
END = datetime.datetime(2024, 1, 1, 11, 0, tzinfo=UTC)

PROFILE = {
    "@id": TRS_ID,
    "trov:hasCapability": [
        {
            "@id": "https://trs.example.org/capability/internet-isolation",
            "@type": "trov:CanProvideInternetIsolation",
        }
    ],
    "trov:hasOperatingProcedure": [
        {
            "@id": RUN,
            "@type": "trov:OperatingProcedure",
            "rdfs:label": "Isolated container run",
            "rdfs:comment": "Runs the command in a container without network.",
            "rdfs:seeAlso": {"@id": DOCS},
        }
    ],
    "trov:disclaimer": "The TRS does not claim the results are correct.",
    "trov:limitation": ["GPU access is not recorded", "Clock is not isolated"],
}


def _make_tro(profile=PROFILE):
    return TransparentResearchObject(trs=TrustedResearchSystem.from_profile(profile))


def _round_trip(tro):
    return TransparentResearchObject.from_jsonld(tro.to_jsonld())


class TestProfile:
    def test_procedures_are_typed(self):
        trs = TrustedResearchSystem.from_profile(PROFILE)

        assert trs.procedures == [
            OperatingProcedure(
                procedure_id=RUN,
                label="Isolated container run",
                comment="Runs the command in a container without network.",
                see_also={"@id": DOCS},
            )
        ]
        assert "trov:hasOperatingProcedure" not in trs.extra_fields

    def test_written_as_given(self):
        trs = TrustedResearchSystem.from_profile(PROFILE)

        written = trs.to_jsonld()

        assert written["trov:hasOperatingProcedure"] == (
            PROFILE["trov:hasOperatingProcedure"]
        )
        # Not yet in the TRACE Specification, so carried through as written.
        assert written["trov:disclaimer"] == PROFILE["trov:disclaimer"]
        assert written["trov:limitation"] == PROFILE["trov:limitation"]

    def test_type_may_be_omitted(self):
        trs = TrustedResearchSystem.from_profile(
            {"trov:hasOperatingProcedure": [{"@id": RUN}]}
        )

        assert trs.to_jsonld()["trov:hasOperatingProcedure"] == [
            {"@id": RUN, "@type": "trov:OperatingProcedure"}
        ]

    def test_single_procedure_need_not_be_in_an_array(self):
        trs = TrustedResearchSystem.from_profile(
            {"trov:hasOperatingProcedure": {"@id": RUN}}
        )

        assert [p.procedure_id for p in trs.procedures] == [RUN]

    def test_none_declared_writes_nothing(self):
        trs = TrustedResearchSystem.from_profile({"@id": TRS_ID})

        assert "trov:hasOperatingProcedure" not in trs.to_jsonld()

    @pytest.mark.parametrize(
        "entry, message",
        [
            ({"rdfs:label": "No id"}, "needs an @id"),
            ("https://trs.example.org/run", "needs an @id"),
            ({"@id": "procedure/0"}, "must be an absolute IRI"),
            ({"@id": "trov:IsolatedRun"}, "must be an absolute IRI"),
            # A TROV term in full is still a TROV term, under any version.
            (
                {"@id": "https://w3id.org/trace/trov/0.2#IsolatedRun"},
                "not a TROV term",
            ),
            (
                {"@id": "https://w3id.org/trace/trov/0.1#IsolatedRun"},
                "not a TROV term",
            ),
            ({"@id": RUN, "@type": "trov:TRSCapability"}, "@type must be"),
            (
                {"@id": RUN, "@type": ["trov:OperatingProcedure", "ex:Other"]},
                "@type must be",
            ),
            ({"@id": RUN, "rdfs:label": ["a", "b"]}, "rdfs:label must be one"),
            ({"@id": RUN, "rdfs:comment": 3}, "rdfs:comment must be one"),
            ({"@id": RUN, "rdfs:seeAlso": DOCS}, "rdfs:seeAlso must be one"),
            (
                {"@id": RUN, "rdfs:seeAlso": [{"@id": DOCS}, {"@id": DOCS}]},
                "rdfs:seeAlso must be one",
            ),
        ],
    )
    def test_malformed_procedure_refused(self, entry, message):
        with pytest.raises(ValueError, match=message):
            TrustedResearchSystem.from_profile({"trov:hasOperatingProcedure": [entry]})

    def test_full_iri_type_accepted(self):
        type_ = "https://w3id.org/trace/trov/0.2#OperatingProcedure"

        trs = TrustedResearchSystem.from_profile(
            {"trov:hasOperatingProcedure": [{"@id": RUN, "@type": type_}]}
        )

        assert trs.procedures[0].procedure_type == type_

    def test_duplicate_procedure_refused(self):
        with pytest.raises(ValueError, match="more than once"):
            TrustedResearchSystem.from_profile(
                {"trov:hasOperatingProcedure": [{"@id": RUN}, {"@id": RUN}]}
            )


class TestDisclaimerAndLimitation:
    def test_typed_from_profile(self):
        trs = TrustedResearchSystem.from_profile(PROFILE)

        assert trs.disclaimer == PROFILE["trov:disclaimer"]
        assert trs.limitation == PROFILE["trov:limitation"]
        assert "trov:disclaimer" not in trs.extra_fields
        assert "trov:limitation" not in trs.extra_fields

    @pytest.mark.parametrize("limitation", [["No GPU"], ["  No GPU", "No clock "]])
    def test_limitation_written_as_given(self, limitation):
        # An array even with one; surrounding whitespace is the TRS's own.
        trs = TrustedResearchSystem.from_profile({"trov:limitation": limitation})

        assert trs.to_jsonld()["trov:limitation"] == limitation

    def test_every_problem_reported_at_once(self):
        with pytest.raises(ValueError) as err:
            TrustedResearchSystem.from_profile(
                {"trov:disclaimer": ["One", "Two"], "trov:limitation": "No GPU"}
            )

        assert "trov:disclaimer must be" in str(err.value)
        assert "trov:limitation must be" in str(err.value)

    def test_neither_by_default(self):
        written = TrustedResearchSystem.from_profile({}).to_jsonld()

        assert "trov:disclaimer" not in written
        assert "trov:limitation" not in written

    @pytest.mark.parametrize(
        "key, value, message",
        [
            (
                "trov:disclaimer",
                ["One", "Two"],
                "trov:disclaimer must be one non-blank",
            ),
            ("trov:disclaimer", {"@value": "x", "@language": "en"}, "one non-blank"),
            ("trov:disclaimer", 3, "one non-blank string"),
            ("trov:limitation", {"@value": "x"}, "trov:limitation must be an array"),
            # tro-checks: multivalued-property-in-array, even with one value.
            ("trov:limitation", "No GPU", "trov:limitation must be an array"),
            ("trov:limitation", ["ok", 3], "array of non-blank strings"),
            ("trov:limitation", [["nested"]], "array of non-blank strings"),
            # The report leaves blanks out, so the declaration would say more
            # than it shows; a TRS with nothing to state omits the property.
            ("trov:disclaimer", "", "one non-blank string"),
            ("trov:disclaimer", " \n\t", "one non-blank string"),
            ("trov:limitation", [], "array of non-blank strings"),
            ("trov:limitation", ["No GPU", ""], "array of non-blank strings"),
            ("trov:limitation", ["   "], "array of non-blank strings"),
        ],
    )
    def test_profile_refused(self, key, value, message):
        with pytest.raises(ValueError, match=f"TRS profile .*{message}"):
            TrustedResearchSystem.from_profile({key: value})

    @pytest.mark.parametrize(
        "key, value",
        [
            ("trov:disclaimer", {"@value": "x", "@language": "en"}),
            ("trov:limitation", ["ok", {"@value": "x"}]),
            ("trov:limitation", "No GPU"),
        ],
    )
    def test_declaration_loads_but_is_not_saved(self, tmp_path, key, value):
        data = _make_tro().to_jsonld()
        data["@graph"][0]["trov:wasAssembledBy"][key] = value

        tro = TransparentResearchObject.from_jsonld(data)

        assert tro.to_jsonld()["@graph"][0]["trov:wasAssembledBy"][key] == value
        with pytest.raises(ValueError, match=f"TRS {key} must be"):
            tro.save(tmp_path / "tro.jsonld")

    @pytest.mark.parametrize(
        "key, value, message",
        [
            (TROV + "limitation", "No GPU", "trov:limitation must be an array"),
            (TROV + "disclaimer", ["One"], "trov:disclaimer must be one"),
        ],
    )
    def test_full_iri_profile_key_checked(self, key, value, message):
        with pytest.raises(ValueError, match=f"TRS profile {message}"):
            TrustedResearchSystem.from_profile({key: value})

    def test_full_iri_profile_key_typed(self):
        trs = TrustedResearchSystem.from_profile(
            {TROV + "disclaimer": "None", TROV + "limitation": ["No GPU"]}
        )

        assert trs.disclaimer == "None"
        assert trs.limitation == ["No GPU"]
        assert trs.extra_fields == {}
        written = trs.to_jsonld()
        assert written["trov:limitation"] == ["No GPU"]
        assert TROV + "limitation" not in written

    @pytest.mark.parametrize("term", ["trov:disclaimer", "trov:limitation"])
    def test_both_spellings_in_profile_refused(self, term):
        value = PROFILE[term]

        with pytest.raises(ValueError, match=f"{term} is given more than once"):
            TrustedResearchSystem.from_profile(
                {term: value, TROV + term[len("trov:") :]: value}
            )

    def test_full_iri_declaration_key_read(self, tmp_path):
        data = _make_tro().to_jsonld()
        trs = data["@graph"][0]["trov:wasAssembledBy"]
        trs[TROV + "limitation"] = trs.pop("trov:limitation")

        tro = TransparentResearchObject.from_jsonld(data)

        assert tro.trs.limitation == PROFILE["trov:limitation"]
        assert tro.trs.extra_fields == {}
        tro.save(tmp_path / "tro.jsonld")

    @pytest.mark.parametrize("term", ["trov:disclaimer", "trov:limitation"])
    def test_both_spellings_in_declaration_load_but_are_not_saved(self, tmp_path, term):
        data = _make_tro().to_jsonld()
        trs = data["@graph"][0]["trov:wasAssembledBy"]
        trs[TROV + term[len("trov:") :]] = trs[term]

        tro = TransparentResearchObject.from_jsonld(data)

        # Neither is read into the typed field; both are kept as written.
        assert getattr(tro.trs, term[len("trov:") :]) is None
        assert set(tro.trs.extra_fields) == {term, TROV + term[len("trov:") :]}
        with pytest.raises(ValueError, match=f"TRS {term} is given more than once"):
            tro.save(tmp_path / "tro.jsonld")

    def test_other_trov_version_refused_in_profile(self):
        with pytest.raises(ValueError, match="is not a term of TROV 0.2"):
            TrustedResearchSystem.from_profile({TROV_0_1 + "limitation": ["No GPU"]})

    def test_other_trov_version_loads_but_is_not_saved(self, tmp_path):
        data = _make_tro().to_jsonld()
        trs = data["@graph"][0]["trov:wasAssembledBy"]
        trs[TROV_0_1 + "limitation"] = trs.pop("trov:limitation")

        tro = TransparentResearchObject.from_jsonld(data)

        assert tro.trs.limitation is None
        assert TROV_0_1 + "limitation" in tro.trs.extra_fields
        with pytest.raises(ValueError, match="is not a term of TROV 0.2"):
            tro.save(tmp_path / "tro.jsonld")

    def test_repeated_limitation_refused(self):
        with pytest.raises(ValueError, match="repeats a limitation"):
            TrustedResearchSystem.from_profile({"trov:limitation": ["a", "a"]})

    def test_key_and_value_problems_reported_together(self):
        with pytest.raises(ValueError) as err:
            TrustedResearchSystem.from_profile(
                {
                    "trov:disclaimer": "x",
                    TROV + "disclaimer": "x",
                    "trov:limitation": "No GPU",
                }
            )

        assert "trov:disclaimer is given more than once" in str(err.value)
        assert "trov:limitation must be an array" in str(err.value)

    @pytest.mark.parametrize("key", ["trov:disclaimer", TROV + "limitation"])
    def test_null_profile_value_dropped(self, key):
        trs = TrustedResearchSystem.from_profile({key: None})

        assert trs.disclaimer is None and trs.limitation is None
        assert trs.extra_fields == {}
        assert key not in trs.to_jsonld()

    def test_null_declaration_value_dropped(self, tmp_path):
        # JSON-LD ignores a property whose value is null, so this is dropped
        # rather than refused.
        data = _make_tro().to_jsonld()
        data["@graph"][0]["trov:wasAssembledBy"]["trov:disclaimer"] = None
        path = tmp_path / "tro.jsonld"

        TransparentResearchObject.from_jsonld(data).save(path)

        written = json.loads(path.read_text())["@graph"][0]["trov:wasAssembledBy"]
        assert "trov:disclaimer" not in written
        assert written["trov:limitation"] == PROFILE["trov:limitation"]

    @pytest.mark.parametrize(
        "null_key, real_key",
        [
            ("trov:disclaimer", TROV + "disclaimer"),
            (TROV + "disclaimer", "trov:disclaimer"),
            # A null under another version is ignored too, not refused.
            (TROV_0_1 + "disclaimer", "trov:disclaimer"),
        ],
    )
    def test_null_beside_a_value_is_dropped(self, tmp_path, null_key, real_key):
        trs = TrustedResearchSystem.from_profile({null_key: None, real_key: "y"})

        assert trs.disclaimer == "y"
        assert trs.extra_fields == {}

        data = _make_tro().to_jsonld()
        written = data["@graph"][0]["trov:wasAssembledBy"]
        del written["trov:disclaimer"]
        written.update({null_key: None, real_key: "y"})
        path = tmp_path / "tro.jsonld"
        TransparentResearchObject.from_jsonld(data).save(path)

        saved = json.loads(path.read_text())["@graph"][0]["trov:wasAssembledBy"]
        assert saved["trov:disclaimer"] == "y"
        assert [k for k in saved if k.endswith("disclaimer")] == ["trov:disclaimer"]

    def test_statement_in_extra_fields_not_saved(self, tmp_path):
        tro = _make_tro({"@id": TRS_ID})
        tro.trs.extra_fields[TROV + "limitation"] = "No GPU"

        with pytest.raises(ValueError, match="set TrustedResearchSystem.limitation"):
            tro.save(tmp_path / "tro.jsonld")

    def test_round_trip(self, tmp_path):
        tro = _make_tro()
        path = tmp_path / "tro.jsonld"

        tro.save(path)
        loaded = TransparentResearchObject.load(path)

        assert loaded.trs.disclaimer == PROFILE["trov:disclaimer"]
        assert loaded.trs.limitation == PROFILE["trov:limitation"]
        assert loaded.to_jsonld() == tro.to_jsonld()


class TestAddPerformance:
    def test_procedure_and_command_recorded(self):
        tro = _make_tro()

        trp = tro.add_performance(
            START, END, procedure=RUN, command="python run.py --seed 1"
        )

        assert trp.procedure_id == RUN
        assert trp.command == "python run.py --seed 1"
        written = tro.to_jsonld()["@graph"][0]["trov:hasPerformance"][0]
        assert written["trov:procedure"] == {"@id": RUN}
        assert written["trov:command"] == "python run.py --seed 1"

    def test_neither_by_default(self):
        tro = _make_tro()

        tro.add_performance(START, END)

        written = tro.to_jsonld()["@graph"][0]["trov:hasPerformance"][0]
        assert "trov:procedure" not in written
        assert "trov:command" not in written

    def test_undeclared_procedure_refused(self):
        tro = _make_tro()

        with pytest.raises(ValueError, match="not an operating procedure"):
            tro.add_performance(START, END, procedure="https://trs.example.org/x")
        assert tro.performances == []

    def test_command_must_be_a_string(self):
        tro = _make_tro()

        with pytest.raises(ValueError, match="one string"):
            tro.add_performance(START, END, command=["python", "run.py"])

    @pytest.mark.parametrize(
        "key",
        [
            "trov:procedure",
            "trov:command",
            "https://w3id.org/trace/trov/0.2#procedure",
            "https://w3id.org/trace/trov/0.2#command",
        ],
    )
    def test_not_through_extra_attributes(self, key):
        tro = _make_tro()

        with pytest.raises(ValueError, match="not in extra_attributes"):
            tro.add_performance(START, END, extra_attributes={key: "x"})

    def test_round_trip(self, tmp_path):
        tro = _make_tro()
        tro.add_performance(START, END, procedure=RUN, command="make all")
        path = tmp_path / "tro.jsonld"

        tro.save(path)
        loaded = TransparentResearchObject.load(path)

        assert loaded.trs.procedures == tro.trs.procedures
        assert loaded.performances[0].procedure_id == RUN
        assert loaded.performances[0].command == "make all"
        assert loaded.performances[0].extra_attributes == {}
        assert loaded.to_jsonld() == tro.to_jsonld()


class TestSave:
    def _loaded(self, edit):
        """Load a declaration after *edit* changes its graph node."""
        tro = _make_tro()
        tro.add_performance(START, END, procedure=RUN, command="make")
        data = tro.to_jsonld()
        edit(data["@graph"][0])
        return TransparentResearchObject.from_jsonld(data)

    @pytest.mark.parametrize(
        "value, message",
        [
            ("https://trs.example.org/isolated-container-run", "not one reference"),
            ([{"@id": RUN}], "not one reference"),
            ({"@id": "https://trs.example.org/x"}, "not an operating procedure"),
        ],
    )
    def test_bad_procedure_loads_but_is_not_saved(self, tmp_path, value, message):
        def edit(graph):
            graph["trov:hasPerformance"][0]["trov:procedure"] = value

        tro = self._loaded(edit)

        assert tro.to_jsonld()["@graph"][0]["trov:hasPerformance"][0][
            "trov:procedure"
        ] == (value)
        with pytest.raises(ValueError, match=f"trp/0: .*{message}"):
            tro.save(tmp_path / "tro.jsonld")

    def test_bad_command_loads_but_is_not_saved(self, tmp_path):
        def edit(graph):
            graph["trov:hasPerformance"][0]["trov:command"] = ["make", "all"]

        tro = self._loaded(edit)

        with pytest.raises(ValueError, match="trov:command .* not one string"):
            tro.save(tmp_path / "tro.jsonld")

    @pytest.mark.parametrize(
        "change, message",
        [
            ({"@type": "trov:Procedure"}, "@type must be"),
            ({"@id": "procedure/0"}, "must be an absolute IRI"),
            ({"rdfs:seeAlso": DOCS}, "rdfs:seeAlso must be one"),
        ],
    )
    def test_bad_trs_procedure_loads_but_is_not_saved(self, tmp_path, change, message):
        def edit(graph):
            graph["trov:wasAssembledBy"]["trov:hasOperatingProcedure"][0].update(change)
            # Keep the performance pointing at the procedure, whatever its id.
            procedure_id = graph["trov:wasAssembledBy"]["trov:hasOperatingProcedure"][
                0
            ]["@id"]
            graph["trov:hasPerformance"][0]["trov:procedure"] = {"@id": procedure_id}

        tro = self._loaded(edit)

        with pytest.raises(ValueError, match=f"operating procedure .*{message}"):
            tro.save(tmp_path / "tro.jsonld")

    @pytest.mark.parametrize("entries", [RUN, [RUN], [RUN, "https://x.org/p"]])
    def test_unreadable_procedure_entry_loads_but_is_not_saved(self, tmp_path, entries):
        # As an earlier release may have carried it, as a vendor key.
        tro = TransparentResearchObject(
            trs=TrustedResearchSystem(
                trs_id=TRS_ID, extra_fields={"trov:hasOperatingProcedure": entries}
            )
        )
        data = tro.to_jsonld()

        loaded = TransparentResearchObject.from_jsonld(data)

        written = loaded.to_jsonld()["@graph"][0]["trov:wasAssembledBy"]
        assert written["trov:hasOperatingProcedure"] == (
            entries if isinstance(entries, list) else [entries]
        )
        with pytest.raises(ValueError, match="entry .* is not a node"):
            loaded.save(tmp_path / "tro.jsonld")

    @pytest.mark.parametrize(
        "second", [RUN, {"@id": RUN, "rdfs:label": "Again"}], ids=["same", "relabelled"]
    )
    def test_duplicate_procedure_loads_but_is_not_saved(self, tmp_path, second):
        def edit(graph):
            procedures = graph["trov:wasAssembledBy"]["trov:hasOperatingProcedure"]
            entry = second if isinstance(second, dict) else {"@id": second}
            procedures.append({"@type": "trov:OperatingProcedure", **entry})

        tro = self._loaded(edit)

        with pytest.raises(ValueError, match="more than once"):
            tro.save(tmp_path / "tro.jsonld")

    def test_procedure_without_id_is_reported_not_a_crash(self, tmp_path):
        def edit(graph):
            graph["trov:wasAssembledBy"]["trov:hasOperatingProcedure"].append(
                {"rdfs:label": "No id"}
            )
            graph["trov:hasPerformance"][0]["trov:procedure"] = {
                "@id": "https://trs.example.org/x"
            }

        tro = self._loaded(edit)

        with pytest.raises(ValueError, match="operating procedure None"):
            tro.save(tmp_path / "tro.jsonld")
        # Naming the procedures it declares must not trip over the missing id.
        with pytest.raises(ValueError, match="not an operating procedure"):
            tro.add_performance(START, END, procedure="https://trs.example.org/x")

    def test_procedure_without_type_is_saved(self, tmp_path):
        # Earlier releases copied profile procedures verbatim, @type or not.
        def edit(graph):
            del graph["trov:wasAssembledBy"]["trov:hasOperatingProcedure"][0]["@type"]

        tro = self._loaded(edit)
        tro.save(tmp_path / "tro.jsonld")

        written = json.loads((tmp_path / "tro.jsonld").read_text())
        procedure = written["@graph"][0]["trov:wasAssembledBy"][
            "trov:hasOperatingProcedure"
        ][0]
        assert procedure["@type"] == "trov:OperatingProcedure"

    def test_full_iri_keys_are_read(self, tmp_path):
        def edit(graph):
            perf = graph["trov:hasPerformance"][0]
            perf[TROV + "procedure"] = perf.pop("trov:procedure")
            perf[TROV + "command"] = perf.pop("trov:command")

        tro = self._loaded(edit)

        assert tro.performances[0].procedure_id == RUN
        assert tro.performances[0].command == "make"
        assert tro.performances[0].extra_attributes == {}
        tro.save(tmp_path / "tro.jsonld")

    @pytest.mark.parametrize("term", ["procedure", "command"])
    def test_given_under_both_names_is_not_saved(self, tmp_path, term):
        def edit(graph):
            perf = graph["trov:hasPerformance"][0]
            perf[TROV + term] = perf["trov:" + term]

        tro = self._loaded(edit)

        with pytest.raises(ValueError, match=f"trov:{term} is given more than once"):
            tro.save(tmp_path / "tro.jsonld")

    @pytest.mark.parametrize("term", ["procedure", "command"])
    def test_null_is_dropped(self, tmp_path, term):
        # As for the TRS's statements: JSON-LD ignores a null property.
        def edit(graph):
            graph["trov:hasPerformance"][0]["trov:" + term] = None

        tro = self._loaded(edit)
        path = tmp_path / "tro.jsonld"
        tro.save(path)

        perf = json.loads(path.read_text())["@graph"][0]["trov:hasPerformance"][0]
        assert "trov:" + term not in perf
        assert tro.performances[0].extra_attributes == {}

    @pytest.mark.parametrize("term", ["procedure", "command"])
    def test_null_beside_a_value_is_dropped(self, tmp_path, term):
        def edit(graph):
            perf = graph["trov:hasPerformance"][0]
            perf[TROV + term] = perf.pop("trov:" + term)
            perf["trov:" + term] = None

        tro = self._loaded(edit)
        tro.save(tmp_path / "tro.jsonld")

        assert tro.performances[0].procedure_id == RUN
        assert tro.performances[0].command == "make"
        assert tro.performances[0].extra_attributes == {}

    def test_procedure_under_other_trov_version_is_not_saved(self, tmp_path):
        def edit(graph):
            perf = graph["trov:hasPerformance"][0]
            perf[TROV_0_1 + "procedure"] = perf.pop("trov:procedure")

        tro = self._loaded(edit)

        assert tro.performances[0].procedure_id is None
        with pytest.raises(ValueError, match="trp/0: .* is not a term of TROV 0.2"):
            tro.save(tmp_path / "tro.jsonld")

    def test_full_iri_procedure_naming_nothing_is_not_saved(self, tmp_path):
        def edit(graph):
            perf = graph["trov:hasPerformance"][0]
            del perf["trov:procedure"]
            perf[TROV + "procedure"] = {"@id": "https://trs.example.org/x"}

        tro = self._loaded(edit)

        with pytest.raises(ValueError, match="not an operating procedure"):
            tro.save(tmp_path / "tro.jsonld")

    def test_unknown_procedure_keys_round_trip(self, tmp_path):
        profile = {
            "@id": TRS_ID,
            "trov:hasOperatingProcedure": [{"@id": RUN, "ex:version": "2"}],
        }
        tro = _make_tro(profile)
        path = tmp_path / "tro.jsonld"

        tro.save(path)

        written = json.loads(path.read_text())["@graph"][0]["trov:wasAssembledBy"]
        assert written["trov:hasOperatingProcedure"][0]["ex:version"] == "2"


@pytest.fixture
def profile_file(tmp_path):
    path = tmp_path / "trs.jsonld"
    path.write_text(json.dumps(PROFILE))
    return str(path)


@pytest.fixture
def declaration(tmp_path, profile_file):
    """A declaration with one arrangement, built with PROFILE."""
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
            profile_file,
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
                "-A",
                "arrangement/0",
                *args,
            ],
        )

    def test_add_with_procedure_and_command(self, declaration):
        result = self._add(
            declaration, "-p", RUN, "--command", "python run.py | tee log"
        )

        assert result.exit_code == 0, result.output
        perf = json.loads(declaration.read_text())["@graph"][0]["trov:hasPerformance"][
            0
        ]
        assert perf["trov:procedure"] == {"@id": RUN}
        assert perf["trov:command"] == "python run.py | tee log"

    def test_undeclared_procedure_is_an_error_not_a_traceback(self, declaration):
        result = self._add(declaration, "--procedure", "https://trs.example.org/x")

        assert result.exit_code == 1
        assert "is not an operating procedure of the TRS" in result.output
        assert result.exception is None or isinstance(result.exception, SystemExit)

    def test_bad_profile_is_an_error_not_a_traceback(self, tmp_path):
        profile = tmp_path / "trs.jsonld"
        profile.write_text(
            json.dumps(
                {**PROFILE, "trov:hasOperatingProcedure": [{"@id": RUN}, {"@id": RUN}]}
            )
        )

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
        assert "more than once" in result.output
        assert result.exception is None or isinstance(result.exception, SystemExit)

    def test_c_is_not_command(self, declaration):
        # -c is the global --extra-context; given here, it must not be
        # recorded as the command.
        result = self._add(declaration, "-c", "ex=http://example.org/")

        assert result.exit_code == 2
        assert "-c is a global option" in result.output
        assert "trov:hasPerformance" not in declaration.read_text() or (
            json.loads(declaration.read_text())["@graph"][0]["trov:hasPerformance"]
            == []
        )

    def test_list_verbose_shows_both(self, declaration):
        self._add(declaration, "--procedure", RUN, "--command", "make all")

        result = CliRunner().invoke(
            cli, ["--declaration", str(declaration), "performance", "list", "-v"]
        )

        assert result.exit_code == 0, result.output
        assert f"  - Procedure: {RUN}\n" in result.output
        assert "  - Command: make all\n" in result.output

    def test_list_verbose_omits_malformed_ones(self, declaration):
        self._add(declaration, "--procedure", RUN, "--command", "make all")
        data = json.loads(declaration.read_text())
        perf = data["@graph"][0]["trov:hasPerformance"][0]
        perf["trov:procedure"] = {"@id": [RUN, DOCS]}
        perf["trov:command"] = ["make", "all"]
        declaration.write_text(json.dumps(data))

        result = CliRunner().invoke(
            cli, ["--declaration", str(declaration), "performance", "list", "-v"]
        )

        assert result.exit_code == 0, result.output
        assert "Procedure" not in result.output
        assert "Command" not in result.output

    def test_list_verbose_omits_absent_ones(self, declaration):
        self._add(declaration)

        result = CliRunner().invoke(
            cli, ["--declaration", str(declaration), "performance", "list", "-v"]
        )

        assert "Procedure" not in result.output
        assert "Command" not in result.output


class TestReport:
    TEMPLATE = str(
        (pathlib.Path(tro_utils.__file__).parent / "default.jinja2").resolve()
    )

    def _report(self, tmp_path, declaration):
        output = tmp_path / "report.md"
        TRO(filepath=str(declaration)).generate_report(self.TEMPLATE, str(output))
        return output.read_text()

    def test_procedures_disclaimer_and_limitations(self, tmp_path, declaration):
        report = self._report(tmp_path, declaration)

        assert "### Operating Procedures" in report
        assert f"| [Isolated container run](<{DOCS}>) | {RUN_MD} | Runs the" in report
        assert "### Disclaimer\n\nThe TRS does not claim" in report
        assert "- GPU access is not recorded\n- Clock is not isolated" in report

    def test_performance_procedure_and_command(self, tmp_path, declaration):
        TestCLI()._add(declaration, "-p", RUN, "--command", "python run.py | tee log")

        report = self._report(tmp_path, declaration)

        assert "| Procedure | Command |" in report
        assert "| Isolated container run | `python run.py \\| tee log` |" in report

    def test_no_columns_when_no_performance_has_them(self, tmp_path, declaration):
        TestCLI()._add(declaration)

        report = self._report(tmp_path, declaration)

        assert "|  Contributed     |\n" in report
        assert "| Command |" not in report

    def test_nothing_when_trs_declares_none(self, tmp_path):
        tro = TRO(filepath=str(tmp_path / "tro.jsonld"))
        tro.save()

        report = self._report(tmp_path, tmp_path / "tro.jsonld")

        assert "Operating Procedures" not in report
        assert "Disclaimer" not in report
        assert "Limitations" not in report

    def test_bare_limitation_string_shown(self, tmp_path):
        # A profile is refused one, but a loaded declaration may hold it.
        path = tmp_path / "tro.jsonld"
        TRO(filepath=str(path)).save()
        data = json.loads(path.read_text())
        data["@graph"][0]["trov:wasAssembledBy"]["trov:limitation"] = "No GPU"
        path.write_text(json.dumps(data))

        report = self._report(tmp_path, path)

        assert "### Limitations\n\n- No GPU\n" in report

    @pytest.mark.parametrize("other", [TROV, TROV_0_1])
    def test_statement_under_any_spelling_shown(self, tmp_path, other):
        # Given twice, or under TROV 0.1, it can't be saved again; but the
        # declaration was signed with it, so the report must show it.
        path = tmp_path / "tro.jsonld"
        TRO(filepath=str(path)).save()
        data = json.loads(path.read_text())
        data["@graph"][0]["trov:wasAssembledBy"].update(
            {
                "trov:disclaimer": "First",
                other + "disclaimer": "Second",
                other + "limitation": ["No GPU"],
            }
        )
        path.write_text(json.dumps(data))

        report = self._report(tmp_path, path)

        assert "### Disclaimer\n\nFirst\n\nSecond\n" in report
        assert "### Limitations\n\n- No GPU\n" in report

    def test_language_tagged_values_shown_as_text(self, tmp_path):
        # A profile is refused these, but a loaded declaration may hold them;
        # the report shows them as text all the same.
        path = tmp_path / "tro.jsonld"
        TRO(filepath=str(path)).save()
        data = json.loads(path.read_text())
        data["@graph"][0]["trov:wasAssembledBy"].update(
            {
                "trov:disclaimer": {"@value": "Nothing more", "@language": "en"},
                "trov:limitation": [
                    {"@value": "No GPU", "@language": "en"},
                    "No clock",
                ],
            }
        )
        path.write_text(json.dumps(data))

        report = self._report(tmp_path, path)

        assert "### Disclaimer\n\nNothing more\n" in report
        assert "### Limitations\n\n- No GPU\n- No clock\n" in report
        assert "@value" not in report

    def test_table_text_is_escaped(self, tmp_path):
        profile = tmp_path / "trs.jsonld"
        procedure = {
            "@id": RUN,
            "rdfs:label": "Run [isolated] | fast",
            "rdfs:comment": "Line one\nline | two",
            "rdfs:seeAlso": {"@id": DOCS},
        }
        profile.write_text(
            json.dumps({**PROFILE, "trov:hasOperatingProcedure": [procedure]})
        )
        tro = TRO(filepath=str(tmp_path / "tro.jsonld"), profile=str(profile))
        tro.add_performance(None, None, procedure=RUN, command="echo `date` | wc")
        tro.save()

        report = self._report(tmp_path, tmp_path / "tro.jsonld")

        assert (
            f"| [Run \\[isolated\\] \\| fast](<{DOCS}>) | {RUN_MD} "
            f"| Line one line \\| two |" in report
        )
        assert "| Run \\[isolated\\] \\| fast | `` echo `date` \\| wc `` |" in report

    def _declared(self, tmp_path, procedure, **profile):
        path = tmp_path / "trs.jsonld"
        path.write_text(
            json.dumps(
                {**PROFILE, "trov:hasOperatingProcedure": [procedure], **profile}
            )
        )
        tro = TRO(filepath=str(tmp_path / "tro.jsonld"), profile=str(path))
        return tro

    def test_command_fence_outruns_its_backticks(self, tmp_path):
        tro = self._declared(tmp_path, {"@id": RUN})
        tro.add_performance(None, None, command="echo ``x`` | y")
        tro.save()

        report = self._report(tmp_path, tmp_path / "tro.jsonld")

        assert "| ``` echo ``x`` \\| y ``` |" in report

    def test_link_survives_backslash_and_angle_bracket(self, tmp_path):
        tro = self._declared(
            tmp_path,
            {
                "@id": RUN,
                "rdfs:label": "Run on C:\\",
                "rdfs:seeAlso": {"@id": "https://docs.example.org/a>b"},
            },
        )
        tro.save()

        report = self._report(tmp_path, tmp_path / "tro.jsonld")

        assert "| [Run on C\\:\\\\](<https://docs.example.org/a\\>b>) |" in report

    def test_trs_text_cannot_become_markup(self, tmp_path):
        tro = self._declared(
            tmp_path,
            {"@id": RUN, "rdfs:comment": "<b>bold</b>"},
            **{
                "trov:disclaimer": "# Not audited\n- really",
                "trov:limitation": ["1. *first*"],
            },
        )
        tro.save()

        report = self._report(tmp_path, tmp_path / "tro.jsonld")

        assert "\\<b\\>bold\\<\\/b\\> |" in report
        assert "### Disclaimer\n\n\\# Not audited \\- really\n" in report
        assert "- 1\\. \\*first\\*\n" in report

    def test_language_tagged_label_and_comment(self, tmp_path):
        tro = self._declared(tmp_path, {"@id": RUN})
        tro.save()
        data = json.loads((tmp_path / "tro.jsonld").read_text())
        procedure = data["@graph"][0]["trov:wasAssembledBy"][
            "trov:hasOperatingProcedure"
        ][0]
        procedure["rdfs:label"] = {"@value": "Run", "@language": "en"}
        procedure["rdfs:comment"] = [{"@value": "In a box", "@language": "en"}]
        (tmp_path / "tro.jsonld").write_text(json.dumps(data))

        report = self._report(tmp_path, tmp_path / "tro.jsonld")

        assert f"| Run | {RUN_MD} | In a box |" in report
        assert "@value" not in report

    def test_empty_label_shows_the_id(self, tmp_path):
        tro = self._declared(tmp_path, {"@id": RUN, "rdfs:label": ""})
        tro.add_performance(None, None, procedure=RUN)
        tro.save()

        report = self._report(tmp_path, tmp_path / "tro.jsonld")

        assert "| Procedure |" in report
        assert f"| {RUN_MD} |" in report

    def test_unhashable_ids_do_not_crash(self, tmp_path):
        tro = self._declared(tmp_path, {"@id": RUN})
        tro.add_performance(None, None, procedure=RUN)
        tro.save()
        data = json.loads((tmp_path / "tro.jsonld").read_text())
        graph = data["@graph"][0]
        graph["trov:wasAssembledBy"]["trov:hasOperatingProcedure"][0]["@id"] = [
            RUN,
            DOCS,
        ]
        graph["trov:hasPerformance"][0]["trov:procedure"] = {"@id": [RUN, DOCS]}
        (tmp_path / "tro.jsonld").write_text(json.dumps(data))

        report = self._report(tmp_path, tmp_path / "tro.jsonld")

        assert "### Operating Procedures" in report

    def test_trs_text_is_shown_as_written(self, tmp_path):
        tro = self._declared(
            tmp_path,
            {"@id": "ex:*emph*<b>x</b>"},
            **{
                "trov:disclaimer": "    Indented. Note!",
                "trov:limitation": ["\tTabbed"],
            },
        )
        tro.save()

        report = self._report(tmp_path, tmp_path / "tro.jsonld")

        assert "| ex\\:\\*emph\\*\\<b\\>x\\<\\/b\\> |" in report
        assert "### Disclaimer\n\nIndented\\. Note\\!\n" in report
        assert "### Limitations\n\n- Tabbed\n\n" in report

    def test_blank_disclaimer_has_no_section(self, tmp_path):
        # A profile is refused blanks, but a loaded declaration may hold them.
        path = tmp_path / "tro.jsonld"
        TRO(filepath=str(path)).save()
        data = json.loads(path.read_text())
        data["@graph"][0]["trov:wasAssembledBy"].update(
            {"trov:disclaimer": " ", "trov:limitation": ["", "   "]}
        )
        path.write_text(json.dumps(data))

        report = self._report(tmp_path, path)

        assert "Disclaimer" not in report
        assert "Limitations" not in report


class TestReportFilters:
    @pytest.mark.parametrize(
        "text, expected",
        [
            ("make all", "`make all`"),
            ("echo `date`", "`` echo `date` ``"),
            ("echo ``x`` | y", "``` echo ``x`` \\| y ```"),
            ("`", "`` ` ``"),
            (" make ", "`  make  `"),
            (" make", "` make`"),
            ("   ", "`   `"),
            (
                "grep 'a\\|b' <x> | y",
                "<code>grep \\'a\\\\&#124;b\\' \\<x\\> &#124; y</code>",
            ),
        ],
    )
    def test_code_span(self, text, expected):
        assert _code_span(text) == expected

    def test_code_span_is_linear(self):
        text = "x" * 200_000 + "`" * 3
        assert _code_span(text).startswith("```` ")

    def test_table_cell(self):
        assert _table_cell("a | b\r\nc\nd") == "a \\| b c d"

    def test_link_target(self):
        assert _link_target("https://x.org/a>b<c\\d|e") == (
            "https://x.org/a\\>b\\<c\\\\d\\|e"
        )

    @pytest.mark.parametrize(
        "text, expected",
        [
            ("Plain words", "Plain words"),
            ("# Heading", "\\# Heading"),
            ("    code?\n  - item", "code\\? \\- item"),
            ("<b>&amp;</b>", "\\<b\\>\\&amp\\;\\<\\/b\\>"),
            ("a\\b", "a\\\\b"),
        ],
    )
    def test_markdown_text(self, text, expected):
        assert _markdown_text(text) == expected
