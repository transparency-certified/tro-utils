"""TrustedResearchSystem and TRSCapability models."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from ._base import TROVModel
from .vocabulary import (
    RDF_TYPE,
    expand_iri,
    is_reserved_iri,
    as_list,
    compact_trov,
    is_trov_term,
    reference_id,
    single_type,
    null_trov_keys,
    read_trov_key,
    trov_key_problem,
    trov_keys,
    trov_name,
    type_names_problem,
    validate_trov_types,
)

# Profile keys that are handled as typed fields on TrustedResearchSystem;
# all other keys are stored verbatim in ``extra_fields``.
_KNOWN_TRS_KEYS = {
    "@id",
    "@type",
    "schema:name",
    "schema:description",
}


def refused_extra_keys(
    extra_fields: dict[str, Any], typed: tuple = (), allowed: tuple = ()
) -> list[str]:
    """Return the keys of *extra_fields* a node may not carry beside its
    typed fields, other than those in *allowed*.

    They are written into the declaration unchecked, so none may say
    anything about the node's identity or type, or anything TROV defines
    about any node.  Each key is checked by what it means (see
    :func:`~tro_utils.models.vocabulary.expand_iri`), not how it is spelled,
    and so is every key of a node nested in one's value.  Refused are:

    * a JSON-LD keyword, but those of a value or list object, a nested
      node's ``@id`` and, if it has none, its ``@type``, which must be names
      (see :func:`~tro_utils.models.vocabulary.type_names_problem`);
    * any key beside a nested node's ``@id``, which would say something
      about the node it names;
    * ``rdf:type``, which would give the node a second type;
    * a TROV term, whose meaning tro-utils would not read from there;
    * on the node itself, another spelling of one of *typed*, the keys its
      typed fields are written under, which would give that property twice.

    Returns:
        The refused keys; one in a nested node as a path, such as
        ``"schema:owner > trov:hasArtifact"``.
    """
    meant = {expand_iri(key) for key in typed}
    refused = []
    for key, value in extra_fields.items():
        if key in allowed:
            continue
        iri = expand_iri(key)
        if _refused_key(iri) or iri in meant:
            refused.append(key)
        else:
            refused.extend(f"{key} > {path}" for path in _refused_nested(value))
    return refused


def _refused_key(iri: Any) -> bool:
    """Return whether *iri*, an expanded key, is a keyword, ``rdf:type`` or a
    TROV term."""
    return not isinstance(iri, str) or (
        iri.startswith("@") or iri == RDF_TYPE or is_trov_term(iri)
    )


# The keys a value object may have; it is a literal, so says nothing about
# any node.
_VALUE_OBJECT_KEYS = {"@value", "@language", "@direction", "@type"}


def _refused_nested(value: Any):
    """Yield the path of each key :func:`refused_extra_keys` refuses in the
    nodes within *value*.

    A value object, such as ``{"@value": ..., "@language": "en"}``, may have
    only the keys of one, and a list object only its ``@list`` or ``@set``,
    whose items are checked in turn.  A node is checked as the node itself
    is, but may also give an ``@id``, and an ``@type`` that is a name or a
    list of names; which nodes it may describe so is left to
    :meth:`TrustedResearchSystem.described_nodes_problem`.
    """
    if isinstance(value, list):
        for item in value:
            yield from _refused_nested(item)
    elif not isinstance(value, dict):
        return
    elif "@value" in value:
        for key, item in value.items():
            if key not in _VALUE_OBJECT_KEYS or (
                key == "@type" and not isinstance(item, str)
            ):
                yield key
    elif "@list" in value or "@set" in value:
        for key, item in value.items():
            if key in ("@list", "@set"):
                yield from (f"{key} > {path}" for path in _refused_nested(item))
            else:
                yield key
    else:
        for key, item in value.items():
            if key == "@id":
                continue
            if key == "@type":
                if type_names_problem(item) is not None:
                    yield key
            elif _refused_key(expand_iri(key)):
                yield key
            else:
                yield from (f"{key} > {path}" for path in _refused_nested(item))


def _described_nodes(value: Any):
    """Yield the path to, and the ``@id`` of, each node within *value* that
    has an ``@id`` and says something about the node it names."""
    if isinstance(value, list):
        for item in value:
            yield from _described_nodes(item)
    elif isinstance(value, dict) and "@value" not in value:
        if "@id" in value and len(value) > 1:
            yield [], value["@id"]
        for key, item in value.items():
            for path, named in _described_nodes(item):
                yield [key, *path], named


def cannot_carry(refused: list[str], node: str, trov_term: str = "a TROV term") -> str:
    """Return the message for *refused*, keys :func:`refused_extra_keys`
    found on a *node* such as ``"procedure"``.

    Args:
        refused: The refused keys.
        node: What the node is, for the message.
        trov_term: How to describe the TROV terms it may not carry.
    """
    return (
        f"has keys it cannot carry: {refused}; other keys may describe the "
        f"{node}, but none, nor any key of a node within one, may be a "
        f"JSON-LD keyword, rdf:type or {trov_term}, nor another spelling of "
        f"a property the {node} gives"
    )


# The TROV properties of a TRS, by their trov: names, and the typed field
# each is held in.  They are read under their trov: names or in full; see
# _read_trov_terms().
_TROV_FIELDS = {
    "trov:publicKey": "public_key",
    "trov:hasCapability": "capabilities",
    "trov:hasOperatingProcedure": "procedures",
    "trov:disclaimer": "disclaimer",
    "trov:limitation": "limitation",
    "trov:customTerm": "custom_terms",
}

#: The one ``@type`` TROV gives an operating procedure.
OPERATING_PROCEDURE = "trov:OperatingProcedure"

#: The TROV class a custom capability type extends, under ``trov:customTerm``.
CUSTOM_CAPABILITY_TYPE = "trov:TRSCapabilityType"
#: The TROV class a custom performance attribute type extends.
CUSTOM_PERFORMANCE_ATTRIBUTE_TYPE = "trov:TRPAttributeType"

# What each kind of typed node may have as a custom type: one the TRS
# declares as a subclass of this.  TROV lets nothing else be extended.
_CUSTOM_TYPE_SUPERCLASSES = {
    "capability": CUSTOM_CAPABILITY_TYPE,
    "performance attribute": CUSTOM_PERFORMANCE_ATTRIBUTE_TYPE,
}

#: Used when a profile identifies the TRS neither by ``@id`` nor by a URL.
UNIDENTIFIED_TRS_ID = "https://w3id.org/trace/tro-utils#unidentified-trs"

#: The form of capability ``@id`` error messages suggest.
EXAMPLE_CAPABILITY_ID = "https://trs.example.org/capability/internet-isolation"

# An absolute IRI and a compact IRI share this shape: a scheme/prefix per
# RFC 3986, a colon, then a non-empty remainder.  What this rules out is a
# bare relative reference such as "trs" or "trs/capability/1", which resolves
# against whatever document happens to contain it.
_IRI_RE = re.compile(r"^(?P<prefix>[A-Za-z][A-Za-z0-9+.\-]*):(?P<rest>.+)$")

# The trov prefix names the vocabulary itself, so a TRS minted under it would
# not be the same TRS wherever it is defined.
_RESERVED_PREFIX = "trov"


def iri_prefix(value: Any) -> str | None:
    """Return the scheme/prefix of *value*, or ``None`` if it is not an IRI.

    Args:
        value: A candidate ``@id``.

    Returns:
        The part before the first colon, or ``None`` when *value* is a
        relative reference, a blank node, or not a string at all.
    """
    if not isinstance(value, str):
        return None
    match = _IRI_RE.match(value)
    return match.group("prefix") if match else None


def is_conforming_trs_id(value: Any) -> bool:
    """Return whether *value* may identify a TRS.

    A TRS ``@id`` must be an absolute IRI, or a compact IRI whose prefix is
    not ``trov``, so that the same TRS carries the same identifier in every
    document that mentions it.

    Args:
        value: A candidate ``@id``.

    Returns:
        ``True`` when *value* conforms.
    """
    prefix = iri_prefix(value)
    return prefix is not None and prefix != _RESERVED_PREFIX


def is_conforming_trs_owned_id(value: Any) -> bool:
    """Return whether *value* may identify a capability, operating procedure
    or custom term of a TRS.

    Each belongs to the TRS rather than to any one declaration, so it has
    to be named the same way everywhere: by a full URL, as the TRACE
    Specification puts it -- an absolute IRI, or a compact IRI, which
    expands to one.  It must not be a TROV term, written under the ``trov``
    prefix or in full: ``trov:CanRecordInternetAccess`` names the class, and
    a capability with that ``@id`` would be the same RDF node as it.

    Args:
        value: A candidate ``@id``.

    Returns:
        ``True`` when *value* conforms.
    """
    return iri_prefix(value) is not None and not is_trov_term(value)


def validate_capability_id(value: Any, source: str = "capability @id") -> str:
    """Return *value* unchanged, or raise if it cannot identify a capability.

    Args:
        value: The candidate ``@id``.
        source: Label for the error message.

    Returns:
        *value*.

    Raises:
        ValueError: If *value* does not conform.  See
            :func:`is_conforming_trs_owned_id`.
    """
    if is_conforming_trs_owned_id(value):
        return value
    raise ValueError(
        f"{source} must be an absolute IRI, such as "
        f"{EXAMPLE_CAPABILITY_ID!r}, or a "
        f"compact IRI outside the TROV namespace, so that trov:warrantedBy "
        f"refers to the same capability wherever it is mentioned; got "
        f"{value!r}. A relative id such as 'trs/capability/1' resolves "
        f"against whichever document contains it, and a TROV term such as "
        f"'trov:CanRecordInternetAccess' names the vocabulary's class, not "
        f"the TRS's capability."
    )


def validate_trs_id(value: Any, source: str = "TRS @id") -> str:
    """Return *value* unchanged, or raise if it cannot identify a TRS.

    Args:
        value: The candidate ``@id``.
        source: Label for the error message.

    Returns:
        *value*.

    Raises:
        ValueError: If *value* does not conform.  See :func:`is_conforming_trs_id`.
    """
    if is_conforming_trs_id(value):
        return value
    raise ValueError(
        f"{source} must be an absolute IRI (e.g. "
        f"'https://example.org/trs') or a compact IRI whose prefix is not "
        f"'{_RESERVED_PREFIX}' (e.g. 'ex:trs'), so that the TRS is the same "
        f"wherever it is defined; got {value!r}"
    )


def validate_procedure_id(value: Any, source: str = "operating procedure @id") -> str:
    """Return *value* unchanged, or raise if it cannot identify a procedure.

    A procedure belongs to the TRS, like a capability, so ``trov:procedure``
    must name it the same way in every declaration: an absolute IRI or a
    compact IRI.  It is the TRS's own, not a vocabulary term, so a TROV
    term is refused, whether written under the ``trov`` prefix or in full.

    Args:
        value: The candidate ``@id``.
        source: Label for the error message.

    Returns:
        *value*.

    Raises:
        ValueError: If *value* does not conform.  See
            :func:`is_conforming_trs_owned_id`.
    """
    if is_conforming_trs_owned_id(value):
        return value
    raise ValueError(
        f"{source} must be an absolute IRI (e.g. "
        f"'https://trs.example.org/isolated-container-run') or a compact IRI "
        f"whose prefix is not '{_RESERVED_PREFIX}', and not a TROV term, so "
        f"that trov:procedure refers to the same procedure wherever it is "
        f"mentioned; got {value!r}"
    )


def _first_duplicate(ids: list[Any]) -> Any:
    """Return the first of *ids* that appears twice, or ``None``."""
    seen: set[Any] = set()
    for id_ in ids:
        if id_ in seen:
            return id_
        seen.add(id_)
    return None


def duplicate_procedure_id(procedures: list["OperatingProcedure"]) -> Any:
    """Return the first ``@id`` two of *procedures* share, or ``None``.

    The ids must already be valid (see :func:`validate_procedure_id`): none
    is a TROV term, so each is written one way only and compared as is.
    """
    return _first_duplicate([procedure.procedure_id for procedure in procedures])


def duplicate_capability_id(capabilities: list["TRSCapability"]) -> Any:
    """Return the first ``@id`` two of *capabilities* share, or ``None``.

    In RDF the two would be one node, of both their types.  The ids must
    already be valid (see :func:`validate_capability_id`): none is a TROV
    term, so each is written one way only and compared as is.
    """
    return _first_duplicate([capability.capability_id for capability in capabilities])


def duplicate_custom_term_id(custom_terms: list["CustomTerm"]) -> Any:
    """Return the first ``@id`` two of *custom_terms* share, or ``None``.

    The ids must already be valid (see :meth:`CustomTerm.problems`): none
    is a TROV term, so they are compared as written.
    """
    return _first_duplicate([term.term_id for term in custom_terms])


def capability_named_as_custom_term(
    capabilities: list["TRSCapability"], custom_terms: list["CustomTerm"]
) -> Any:
    """Return the first capability ``@id`` that is also the ``@id`` of one of
    *custom_terms*, or ``None``.

    In RDF the two would be one node, both a capability and the class
    declaration of a type.  Ids are compared as written, as custom terms
    are matched (see :func:`custom_type_problem`).
    """
    term_ids = {term.term_id for term in custom_terms}
    for capability in capabilities:
        if capability.capability_id in term_ids:
            return capability.capability_id
    return None


def custom_type_problem(
    type_: Any, role: str, custom_terms: list["CustomTerm"]
) -> str | None:
    """Return why *type_* may not be the ``@type`` of a *role*, or ``None``.

    A TROV term is left to :func:`~tro_utils.models.vocabulary.validate_trov_types`.
    Any other type is the TRS's own, and the TRACE Specification requires
    it declared under ``trov:customTerm`` as a subclass of the TROV class
    a *role* type extends.  Declarations are matched as written: one under
    ``mytrs:`` does not declare the same term written in full.

    Args:
        type_: The ``@type`` of a capability or performance attribute.
        role: ``"capability"`` or ``"performance attribute"``.
        custom_terms: The TRS's ``trov:customTerm`` entries.
    """
    if is_trov_term(type_):
        return None
    superclass = _CUSTOM_TYPE_SUPERCLASSES[role]
    declared = [term for term in custom_terms if term.term_id == type_]
    if any(term.superclass == superclass for term in declared):
        return None
    if declared:
        return (
            f"{type_!r} is declared under trov:customTerm as a subclass of "
            f"{declared[0].superclass!r}, not of {superclass!r}, which a "
            f"{role} type extends"
        )
    return (
        f"{type_!r} is not a {role} type TROV defines, nor one the TRS "
        f"declares under trov:customTerm as a subclass of {superclass!r}"
    )


def _read_trov_terms(node: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Return the TROV properties of a TRS from *node*, by their ``trov:``
    names, and the keys they were read from.

    Each is read whether written as a ``trov:`` name or as a full IRI; see
    :func:`~tro_utils.models.vocabulary.read_trov_key`.  One given under
    both spellings, or under another TROV version's namespace, is not read:
    it stays among the TRS's other keys, and :func:`trov_fields_problem`
    reports it.

    A key whose value is ``null`` is dropped, under any spelling and
    whatever else is given: JSON-LD ignores a property whose value is
    ``null``.
    """
    values: dict[str, Any] = {}
    read: list[str] = []
    for term in _TROV_FIELDS:
        key, value = read_trov_key(node, term)
        if key is not None:
            values[term] = value
            read.append(key)
        read.extend(null_trov_keys(node, term))
    return values, read


def trov_fields_problem(
    rest: dict[str, Any],
    given: dict[str, bool],
    disclaimer: Any,
    limitation: Any,
) -> str | None:
    """Return everything wrong with how a TRS gives its TROV properties,
    and with its ``trov:disclaimer`` and ``trov:limitation``, in one
    message, or ``None``.

    This is the check a profile gets when it loads and a TRS gets on save.

    Args:
        rest: The TRS's keys other than those its TROV properties were read
            from (see :func:`_read_trov_terms`); a key there naming one is
            given twice, under another TROV version, or outside its typed
            field.
        given: For each ``trov:`` name in :data:`_TROV_FIELDS`, whether the
            TRS has a value for it.
        disclaimer: The ``trov:disclaimer`` value as written, or ``None``.
        limitation: The ``trov:limitation`` value as written, or ``None``.
    """
    problems = []
    for term, field_name in _TROV_FIELDS.items():
        problem = trov_key_problem(rest, term, given.get(term, False))
        if problem is None and trov_keys(rest, term):
            problem = (
                f"{term} is in extra_fields; set "
                f"TrustedResearchSystem.{field_name} instead"
            )
        if problem is not None:
            problems.append(problem)
    problem = statement_problem(disclaimer, limitation)
    if problem is not None:
        problems.append(problem)
    return "; ".join(problems) or None


# What profiles written before 0.5.0 gave the TRS under trov: names, which
# TROV never defined, and the schema.org property each stood for.
_LEGACY_TRS_KEYS = {
    "trov:name": "schema:name",
    "trov:description": "schema:description",
    "trov:owner": "schema:owner",
    "trov:contact": "schema:email",
    "trov:url": "schema:url",
}


def extra_fields_problem(extra: dict[str, Any]) -> str | None:
    """Return what is wrong with the keys of a TRS outside its typed fields,
    or ``None``.

    None may be one :func:`refused_extra_keys` refuses.  A key naming one of
    the TRS's own TROV properties is left to :func:`trov_fields_problem`,
    which says what is wrong with it; any other TROV term is one TROV does
    not define for a TRS -- ``trov:url`` or ``trov:owner``, say, which
    releases before 0.5.0 wrote for schema.org properties.
    """
    # Whatever its value, even null, or the version it is written under.
    own = {term[len("trov:") :] for term in _TROV_FIELDS}
    refused = [
        key
        for key in refused_extra_keys(
            extra, typed=("schema:name", "schema:description")
        )
        if trov_name(expand_iri(key)) not in own
    ]
    if not refused:
        return None
    renames = [
        f"{key} -> {_LEGACY_TRS_KEYS[f'trov:{trov_name(expand_iri(key))}']}"
        for key in refused
        if f"trov:{trov_name(expand_iri(key))}" in _LEGACY_TRS_KEYS
    ]
    hint = f"; rename {', '.join(renames)}" if renames else ""
    return (
        cannot_carry(refused, "TRS", "a TROV term TROV does not define for a TRS")
        + f"; describe it with schema.org terms{hint}"
    )


#: The ``@type`` tro-utils writes for a TRS, which a profile may repeat.
TRS_TYPES = ("trov:TrustedResearchSystem", "schema:Organization")


def trs_type_problem(value: Any) -> str | None:
    """Return what is wrong with a profile's ``@type`` for the TRS, or
    ``None``.

    tro-utils writes :data:`TRS_TYPES`, so a profile may leave ``@type`` out
    or give none, or give those, however written, as a string or a list;
    another type would be dropped without a word, as ``rdf:type`` would not
    be.
    """
    known = {expand_iri(t) for t in TRS_TYPES}
    if all(isinstance(t, str) and expand_iri(t) in known for t in as_list(value)):
        return None
    return (
        f"@type must be one or both of {list(TRS_TYPES)}, which is what is "
        f"written; got {value!r}"
    )


def statement_problem(disclaimer: Any, limitation: Any) -> str | None:
    """Return what keeps a TRS's ``trov:disclaimer`` and ``trov:limitation``
    from conforming, or ``None`` if both do.

    The disclaimer is at most one plain string, and the limitations an
    array of plain strings, one per limitation, even when there is one.
    The TRACE Specification does not describe them yet, so this follows
    tro-checks, which refuses a bare string for ``trov:limitation``
    (``multivalued-property-in-array``) and a value object such as
    ``{"@value": ..., "@language": "en"}`` in either.

    A blank disclaimer, an empty array, or a blank limitation is refused
    too: the report leaves blanks out, so a signed declaration would say
    something its report does not show.  A TRS with nothing to state
    leaves the property out.  So is a limitation given twice: the array is
    a set in RDF, so the declaration's graph holds it once while the
    report would list it twice.

    Args:
        disclaimer: The ``trov:disclaimer`` value as written, or ``None``.
        limitation: The ``trov:limitation`` value as written, or ``None``.

    Returns:
        Every problem, in one message, so that both can be fixed at once.
    """

    def is_text(value: Any) -> bool:
        return isinstance(value, str) and bool(value.strip())

    problems = []
    if disclaimer is not None and not is_text(disclaimer):
        problems.append(
            f"trov:disclaimer must be one non-blank string; got {disclaimer!r}"
        )
    if limitation is not None and not (
        isinstance(limitation, list)
        and limitation
        and all(is_text(item) for item in limitation)
    ):
        problems.append(
            f"trov:limitation must be an array of non-blank strings, one per "
            f"limitation, even when there is one; got {limitation!r}"
        )
    elif limitation is not None and len(set(limitation)) < len(limitation):
        problems.append(f"trov:limitation repeats a limitation; got {limitation!r}")
    return "; ".join(problems) or None


@dataclass
class OperatingProcedure(TROVModel):
    """An operating procedure a :class:`TrustedResearchSystem` declares.

    A performance names the one it followed with ``trov:procedure``, so the
    ``@id`` has to name the same procedure in every declaration -- see
    :func:`validate_procedure_id`.  ``rdfs:label``, ``rdfs:comment`` and
    ``rdfs:seeAlso`` describe it; any other key is kept in
    :attr:`extra_fields` and written back verbatim.
    """

    procedure_id: str
    # As written: TROV gives it one, trov:OperatingProcedure, which save()
    # checks.
    procedure_type: Any = OPERATING_PROCEDURE
    label: Any = None
    comment: Any = None
    # As written; a reference such as {"@id": "https://docs.example.org/..."}.
    see_also: Any = None
    extra_fields: dict[str, Any] = field(default_factory=dict)

    def problems(self) -> list[str]:
        """Return what keeps this procedure from conforming, if anything.

        Its ``@id`` must be an absolute or compact IRI, its ``@type``
        ``trov:OperatingProcedure``, ``rdfs:label`` and ``rdfs:comment``
        at most one string each, and ``rdfs:seeAlso`` at most one reference.
        No other key may be one :func:`refused_extra_keys` refuses.
        """
        problems = []
        try:
            validate_procedure_id(self.procedure_id)
        except ValueError as err:
            problems.append(str(err))
        if (
            not isinstance(self.procedure_type, str)
            or compact_trov(self.procedure_type) != OPERATING_PROCEDURE
        ):
            problems.append(
                f"@type must be {OPERATING_PROCEDURE!r}; got {self.procedure_type!r}"
            )
        for key, value in (("rdfs:label", self.label), ("rdfs:comment", self.comment)):
            if value is not None and not isinstance(value, str):
                problems.append(f"{key} must be one string; got {value!r}")
        if self.see_also is not None and self.see_also_id is None:
            problems.append(
                f"rdfs:seeAlso must be one reference, such as "
                f'{{"@id": "https://docs.example.org/procedure"}}; '
                f"got {self.see_also!r}"
            )
        refused = refused_extra_keys(
            self.extra_fields, typed=("rdfs:label", "rdfs:comment", "rdfs:seeAlso")
        )
        if refused:
            problems.append(cannot_carry(refused, "procedure"))
        return problems

    @property
    def see_also_id(self) -> str | None:
        """The ``@id`` ``rdfs:seeAlso`` refers to, or ``None`` if it is not
        one reference."""
        return reference_id(self.see_also)

    def validate(self) -> None:
        """Raise if this procedure does not conform; see :meth:`problems`.

        Raises:
            ValueError: Naming the procedure and every problem.
        """
        problems = self.problems()
        if problems:
            raise ValueError(
                f"operating procedure {self.procedure_id!r}: {'; '.join(problems)}"
            )

    # ------------------------------------------------------------------
    # Convenience constructors
    # ------------------------------------------------------------------

    @classmethod
    def from_profile_entry(cls, data: Any) -> "OperatingProcedure":
        """Build a procedure from one ``trov:hasOperatingProcedure`` entry.

        The ``@id`` is required; ``@type`` may be omitted, as there is only
        one it can be.

        Raises:
            ValueError: If the entry does not conform; see :meth:`problems`.
        """
        if not isinstance(data, dict) or "@id" not in data:
            raise ValueError(
                f"A TRS profile operating procedure needs an @id; got {data!r}"
            )
        procedure = cls.from_jsonld(data)
        procedure.validate()
        return procedure

    # ------------------------------------------------------------------
    # JSON-LD serialisation
    # ------------------------------------------------------------------

    def to_jsonld(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            **self.extra_fields,
            "@id": self.procedure_id,
            "@type": self.procedure_type,
        }
        if self.label is not None:
            result["rdfs:label"] = self.label
        if self.comment is not None:
            result["rdfs:comment"] = self.comment
        if self.see_also is not None:
            result["rdfs:seeAlso"] = self.see_also
        return result

    @classmethod
    def from_jsonld(cls, data: dict[str, Any]) -> "OperatingProcedure":
        """Deserialise from a declaration, permissively.

        Nothing is validated, so that a declaration with a malformed
        procedure loads; ``save()`` reports it.  A missing ``@type`` is
        taken to be the only one it can be, as in a profile: earlier
        releases copied profile procedures into declarations verbatim.
        """
        known = {"@id", "@type", "rdfs:label", "rdfs:comment", "rdfs:seeAlso"}
        return cls(
            procedure_id=data.get("@id"),
            procedure_type=data.get("@type", OPERATING_PROCEDURE),
            label=data.get("rdfs:label"),
            comment=data.get("rdfs:comment"),
            see_also=data.get("rdfs:seeAlso"),
            extra_fields={k: v for k, v in data.items() if k not in known},
        )


@dataclass
class CustomTerm(TROVModel):
    """A custom type a :class:`TrustedResearchSystem` declares under
    ``trov:customTerm``.

    A capability or performance attribute whose ``@type`` is not a TROV
    term needs one, stating with ``rdfs:subClassOf`` which TROV class the
    type extends: :data:`CUSTOM_CAPABILITY_TYPE` or
    :data:`CUSTOM_PERFORMANCE_ATTRIBUTE_TYPE`.  Any other key is kept in
    :attr:`extra_fields` and written back verbatim.
    """

    # As written; the custom type, e.g. "mytrs:CanProvideAuditLogging".
    term_id: Any
    # As written; a reference such as {"@id": "trov:TRSCapabilityType"}.
    subclass_of: Any = None
    extra_fields: dict[str, Any] = field(default_factory=dict)

    @property
    def superclass(self) -> str | None:
        """The ``trov:`` name of the class ``rdfs:subClassOf`` refers to, or
        ``None`` if it is not one reference."""
        return compact_trov(reference_id(self.subclass_of))

    def problems(self) -> list[str]:
        """Return what keeps this declaration from conforming, if anything.

        Its ``@id`` must be an absolute or compact IRI outside the TROV
        namespace, and ``rdfs:subClassOf`` one reference to
        ``trov:TRSCapabilityType`` or ``trov:TRPAttributeType``, as
        tro-checks requires (``custom-terms-not-trov``,
        ``custom-term-superclasses-extensible``).  No other key may be one
        :func:`refused_extra_keys` refuses, but ``@type``, which may name
        any class but a TROV one.
        """
        problems = []
        if not is_conforming_trs_owned_id(self.term_id):
            problems.append(
                f"@id must be an absolute IRI or a compact IRI outside the "
                f"TROV namespace, e.g. 'mytrs:CanProvideAuditLogging'; got "
                f"{self.term_id!r}"
            )
        if self.superclass not in _CUSTOM_TYPE_SUPERCLASSES.values():
            problems.append(
                f"rdfs:subClassOf must be one reference to "
                f"{CUSTOM_CAPABILITY_TYPE!r} or "
                f"{CUSTOM_PERFORMANCE_ATTRIBUTE_TYPE!r}, such as "
                f'{{"@id": "{CUSTOM_CAPABILITY_TYPE}"}}; got {self.subclass_of!r}'
            )
        # A custom term is a class, and may say so with @type, e.g.
        # rdfs:Class: one name or a list of names, none a TROV class, which
        # would make it a TROV node.
        refused = refused_extra_keys(
            self.extra_fields, typed=("rdfs:subClassOf",), allowed=("@type",)
        )
        if refused:
            problems.append(cannot_carry(refused, "term"))
        if "@type" in self.extra_fields:
            problem = type_names_problem(self.extra_fields["@type"])
            if problem is not None:
                problems.append(problem)
        return problems

    def validate(self) -> None:
        """Raise if this declaration does not conform; see :meth:`problems`.

        Raises:
            ValueError: Naming the term and every problem.
        """
        problems = self.problems()
        if problems:
            raise ValueError(f"custom term {self.term_id!r}: {'; '.join(problems)}")

    # ------------------------------------------------------------------
    # Convenience constructors
    # ------------------------------------------------------------------

    @classmethod
    def from_profile_entry(cls, data: Any) -> "CustomTerm":
        """Build a declaration from one ``trov:customTerm`` profile entry.

        Raises:
            ValueError: If the entry does not conform; see :meth:`problems`.
        """
        if not isinstance(data, dict):
            raise ValueError(
                f"A TRS profile custom term is a node with an @id and "
                f"rdfs:subClassOf; got {data!r}"
            )
        term = cls.from_jsonld(data)
        term.validate()
        return term

    # ------------------------------------------------------------------
    # JSON-LD serialisation
    # ------------------------------------------------------------------

    def to_jsonld(self) -> dict[str, Any]:
        result: dict[str, Any] = {**self.extra_fields, "@id": self.term_id}
        if self.subclass_of is not None:
            result["rdfs:subClassOf"] = self.subclass_of
        return result

    @classmethod
    def from_jsonld(cls, data: dict[str, Any]) -> "CustomTerm":
        """Deserialise from a declaration, permissively; ``save()`` reports
        a declaration that does not conform."""
        known = {"@id", "rdfs:subClassOf"}
        return cls(
            term_id=data.get("@id"),
            subclass_of=data.get("rdfs:subClassOf"),
            extra_fields={k: v for k, v in data.items() if k not in known},
        )


@dataclass
class TRSCapability(TROVModel):
    """A single capability declared by a :class:`TrustedResearchSystem`.

    The ``@id`` is what ``trov:warrantedBy`` points at from a performance
    attribute, so it has to name the same capability in every declaration --
    see :func:`is_conforming_trs_owned_id`.  Any other key, such as
    ``rdfs:label`` or an ``rdfs:seeAlso`` link to the TRS's documentation of
    the capability, is kept in :attr:`extra_fields` and written back
    verbatim, unless it would change what the capability is -- see
    :meth:`extra_fields_problem`.
    """

    capability_id: str
    # As written: a TROV term may be written as a full IRI, and comparisons
    # use its trov: name (see compact_trov).
    capability_type: str
    extra_fields: dict[str, Any] = field(default_factory=dict)

    def extra_fields_problem(self) -> str | None:
        """Return what is wrong with the keys in :attr:`extra_fields`, or
        ``None``.

        They are written into the declaration unchecked, so none may say
        anything about the capability's identity or type, or about any
        other node: a JSON-LD keyword such as ``@context`` or ``@reverse``,
        ``rdf:type``, which would give the capability a second type, and a
        TROV term, whose meaning tro-utils would not read from there.
        """
        refused = refused_extra_keys(self.extra_fields)
        if not refused:
            return None
        return f"Capability {self.capability_id!r} " + cannot_carry(
            refused, "capability"
        )

    # ------------------------------------------------------------------
    # Convenience constructors
    # ------------------------------------------------------------------

    @classmethod
    def from_profile_entry(cls, data: Any) -> "TRSCapability":
        """Build a capability from one ``trov:hasCapability`` profile entry.

        Args:
            data: Dict with ``@id`` and ``@type``; other keys are kept in
                :attr:`extra_fields`.

        Returns:
            :class:`TRSCapability` instance.

        Raises:
            ValueError: If the entry has no ``@id``, or one that cannot
                identify a capability, or has no usable ``@type`` -- among
                them a ``trov:`` type TROV does not define as a capability
                -- or has a key :meth:`extra_fields_problem` refuses.
                A type of the TRS's own is checked against its
                ``trov:customTerm`` by
                :meth:`TrustedResearchSystem.from_profile`.
        """
        from tro_utils import TROVCapability  # avoid circular at module level

        if not isinstance(data, dict):
            raise ValueError(
                f"A TRS profile capability is a node with an @type; got {data!r}"
            )
        # Every problem at once, so that each run does not report only one.
        problems = []
        capability_type = data.get("@type")
        try:
            capability_type = single_type(data, "TRS profile capability")
            # Checked here, not only at save(), so that a profile naming no
            # TROV capability fails before an arrangement is hashed.
            validate_trov_types(capability_type, TROVCapability, "capability")
        except ValueError as err:
            problems.append(str(err))
        # Named by its type, a capability would be the same RDF node as the
        # TROV class or trov:customTerm declaration; tro-utils mints no URL
        # in the TRS's namespace for it.
        if "@id" not in data:
            problems.append(
                f"A TRS profile capability needs an @id, a URL the TRS "
                f"controls such as {EXAMPLE_CAPABILITY_ID!r}; "
                f"the {capability_type!r} capability has none"
            )
        else:
            try:
                validate_capability_id(data["@id"], "TRS profile capability @id")
            except ValueError as err:
                problems.append(str(err))
        capability = cls(
            capability_id=data.get("@id"),
            capability_type=capability_type,
            extra_fields=_capability_extra_fields(data),
        )
        problem = capability.extra_fields_problem()
        if problem is not None:
            problems.append(problem)
        if problems:
            raise ValueError("; ".join(problems))
        return capability

    # ------------------------------------------------------------------
    # JSON-LD serialisation
    # ------------------------------------------------------------------

    def to_jsonld(self) -> dict[str, Any]:
        return {
            **self.extra_fields,
            "@id": self.capability_id,
            "@type": self.capability_type,
        }

    @classmethod
    def from_jsonld(cls, data: dict[str, Any]) -> "TRSCapability":
        """Deserialise from a declaration, permissively.

        Declarations written before capabilities were named by a conforming
        IRI have to stay loadable, and reportable and verifiable: those from
        earlier 0.x releases carry a TROV term such as
        ``trov:CanProvideInternetIsolation`` as the ``@id``, older ones a
        relative ``@id``.  So nothing is validated here, and a missing
        ``@id`` is read as ``None``; ``save()`` reports any of these, and
        an extra key :meth:`extra_fields_problem` refuses.
        :meth:`from_profile_entry` is the checked path.
        """
        return cls(
            capability_id=data.get("@id"),
            capability_type=single_type(data, "capability", RuntimeError),
            extra_fields=_capability_extra_fields(data),
        )


def _capability_extra_fields(data: dict[str, Any]) -> dict[str, Any]:
    """Return the keys of a capability node other than ``@id`` and ``@type``."""
    return {k: v for k, v in data.items() if k not in ("@id", "@type")}


@dataclass
class TrustedResearchSystem(TROVModel):
    """A Trusted Research System (TRS) that assembled and/or ran a TRO.

    The TRS is a ``schema:Organization``, so it is described with schema.org
    properties: ``schema:name`` and ``schema:description`` are typed fields,
    and the rest (``schema:url``, ``schema:email``, ``schema:owner``, plus any
    vendor-specific keys) are stored in :attr:`extra_fields` and round-tripped
    verbatim through ``to_jsonld()`` / ``from_jsonld()``.
    """

    trs_id: str = UNIDENTIFIED_TRS_ID
    name: str = ""
    description: str = ""
    public_key: str | None = None
    capabilities: list[TRSCapability] = field(default_factory=list)
    procedures: list[OperatingProcedure] = field(default_factory=list)
    # The custom capability and performance attribute types the TRS
    # declares under trov:customTerm.
    custom_terms: list[CustomTerm] = field(default_factory=list)
    # Entries of trov:hasCapability, trov:hasOperatingProcedure and
    # trov:customTerm in a loaded declaration that are not nodes -- a bare
    # IRI, say.  Kept so that save() reports them rather than dropping them
    # unseen.
    unreadable_capabilities: list[Any] = field(default_factory=list)
    unreadable_procedures: list[Any] = field(default_factory=list)
    unreadable_custom_terms: list[Any] = field(default_factory=list)
    # trov:disclaimer and trov:limitation, as written: what the TRS does not
    # claim, as one string, and what it does not enforce or record, an
    # array of one string per limitation.  See statement_problem().
    disclaimer: Any = None
    limitation: Any = None
    extra_fields: dict[str, Any] = field(default_factory=dict)
    # The @type of a loaded declaration, as written.  TRS_TYPES is what is
    # written back, so save() refuses any other rather than drop it.
    type_as_written: Any = None

    # ------------------------------------------------------------------
    # Convenience constructors
    # ------------------------------------------------------------------

    @classmethod
    def from_profile(
        cls, profile: dict[str, Any], trs_id: str | None = None
    ) -> "TrustedResearchSystem":
        """Load a TRS from the profile dict used by the existing CLI.

        The profile format mirrors what is stored under ``trov:wasAssembledBy``
        in a JSON-LD document.  All unrecognised keys are preserved in
        :attr:`extra_fields`.

        The identifier is taken from *trs_id*, else the profile's ``@id``, else
        its ``schema:url``, else :data:`UNIDENTIFIED_TRS_ID`.  Whichever is
        used must conform -- see :func:`validate_trs_id`.

        Args:
            profile: Dict with optional keys ``@id``, ``schema:name``,
                ``schema:description``, ``trov:publicKey``,
                ``trov:hasCapability``, ``trov:hasOperatingProcedure``,
                ``trov:customTerm``, ``trov:disclaimer``,
                ``trov:limitation``, plus any vendor-specific fields.
            trs_id: Overrides the ``@id`` carried by *profile*.

        Returns:
            :class:`TrustedResearchSystem` instance.

        Raises:
            ValueError: If *profile* is not a dict, if the resolved
                identifier does not conform, if a capability, operating
                procedure or custom term does not, if a capability's type
                is neither TROV's nor declared as a custom capability type
                (see :func:`custom_type_problem`), or if
                ``trov:disclaimer`` or ``trov:limitation`` does not -- see
                :func:`trov_fields_problem`.
        """
        if not isinstance(profile, dict):
            raise ValueError(f"A TRS profile is a JSON object; got {profile!r}")
        # Every problem at once, so that each run does not report only one.
        problems: list[str] = []

        def entries(build, term):
            built = []
            for entry in as_list(values.get(term)):
                try:
                    built.append(build(entry))
                except ValueError as err:
                    problems.append(str(err))
            return built

        values, read = _read_trov_terms(profile)
        capabilities = entries(TRSCapability.from_profile_entry, "trov:hasCapability")
        procedures = entries(
            OperatingProcedure.from_profile_entry, "trov:hasOperatingProcedure"
        )
        custom_terms = entries(CustomTerm.from_profile_entry, "trov:customTerm")
        duplicate = duplicate_procedure_id(procedures)
        if duplicate is not None:
            problems.append(
                f"The TRS profile declares operating procedure "
                f"{duplicate!r} more than once"
            )
        duplicate = duplicate_capability_id(capabilities)
        if duplicate is not None:
            problems.append(
                f"The TRS profile declares capability {duplicate!r} more than once"
            )
        duplicate = duplicate_custom_term_id(custom_terms)
        if duplicate is not None:
            problems.append(
                f"The TRS profile declares custom term {duplicate!r} more than once"
            )
        for capability in capabilities:
            problem = custom_type_problem(
                capability.capability_type, "capability", custom_terms
            )
            if problem is not None:
                problems.append(
                    f"TRS profile capability {capability.capability_id!r}: {problem}"
                )
        clash = capability_named_as_custom_term(capabilities, custom_terms)
        if clash is not None:
            problems.append(
                f"TRS profile capability {clash!r} has the @id of a custom "
                f"term the profile declares"
            )
        resolved_id = UNIDENTIFIED_TRS_ID
        try:
            resolved_id = cls._resolve_profile_id(profile, trs_id)
        except ValueError as err:
            problems.append(str(err))
        trs = cls(
            trs_id=resolved_id,
            name=profile.get("schema:name", ""),
            description=profile.get("schema:description", ""),
            public_key=values.get("trov:publicKey"),
            capabilities=capabilities,
            procedures=procedures,
            custom_terms=custom_terms,
            disclaimer=values.get("trov:disclaimer"),
            limitation=values.get("trov:limitation"),
            extra_fields={
                k: v
                for k, v in profile.items()
                if k not in _KNOWN_TRS_KEYS and k not in read
            },
            type_as_written=profile.get("@type"),
        )
        problems += [f"TRS profile {problem}" for problem in trs.problems()]
        if problems:
            raise ValueError("; ".join(problems))
        return trs

    def problems(self, context: dict[str, Any] | None = None) -> list[str]:
        """Return what keeps the TRS's own keys from conforming: its
        ``@type`` (see :func:`trs_type_problem`), how it gives its TROV
        properties and its disclaimer and limitations (see
        :meth:`trov_fields_problem`), its other keys (see
        :meth:`extra_fields_problem`), and the nodes any of the
        declaration's other keys describe (see
        :meth:`described_nodes_problem`).

        This is the check a profile gets when it loads and a TRS gets on
        save; its capabilities, procedures and custom terms are otherwise
        checked apart.

        Args:
            context: The context the declaration is read with, by default
                :data:`~tro_utils.models.vocabulary.CORE_CONTEXT`.
        """
        return [
            problem
            for problem in (
                trs_type_problem(self.type_as_written),
                self.trov_fields_problem(),
                self.extra_fields_problem(),
                self.described_nodes_problem(context),
            )
            if problem is not None
        ]

    def described_nodes_problem(
        self, context: dict[str, Any] | None = None
    ) -> str | None:
        """Return which nodes within the other keys of the TRS, its
        capabilities, procedures and custom terms describe one they may
        not, or ``None``.

        A node there with an ``@id`` and other keys says something about the
        node it names.  That may be anyone's, such as an owner named by an
        ORCID, but not one the declaration itself defines, which would be
        given a second type or superclass unchecked, nor a term of the rdf,
        rdfs, schema.org or TROV vocabularies.  Both are compared by what
        they mean under *context*, not how they are spelled.

        Args:
            context: The context the declaration is read with, by default
                :data:`~tro_utils.models.vocabulary.CORE_CONTEXT`.
        """
        nodes = [
            ("TRS", self.trs_id, self.extra_fields),
            *(
                ("capability", c.capability_id, c.extra_fields)
                for c in self.capabilities
            ),
            *(("procedure", p.procedure_id, p.extra_fields) for p in self.procedures),
            *(("custom term", t.term_id, t.extra_fields) for t in self.custom_terms),
        ]
        own = {expand_iri(node_id, context) for _, node_id, _ in nodes}
        found = []
        for kind, node_id, extra in nodes:
            for key, value in extra.items():
                for path, named in _described_nodes(value):
                    iri = expand_iri(named, context)
                    if not isinstance(iri, str) or iri in own or is_reserved_iri(iri):
                        found.append(f"{kind} {node_id!r}: {' > '.join([key, *path])}")
        if not found:
            return None
        return (
            f"has nodes describing what they may not: {found}; a node within "
            f"a key may have an @id beside other keys, but not one of a node "
            f"the declaration defines (the TRS, a capability, procedure or "
            f"custom term) nor a term of rdf, rdfs, schema.org or TROV; refer "
            f"to one with an @id alone"
        )

    def trov_fields_problem(self) -> str | None:
        """Return everything wrong with this TRS's TROV properties, as a
        profile is checked when it loads; see :func:`trov_fields_problem`."""
        given = {
            "trov:publicKey": self.public_key is not None,
            "trov:hasCapability": bool(
                self.capabilities or self.unreadable_capabilities
            ),
            "trov:hasOperatingProcedure": bool(
                self.procedures or self.unreadable_procedures
            ),
            "trov:disclaimer": self.disclaimer is not None,
            "trov:limitation": self.limitation is not None,
            "trov:customTerm": bool(self.custom_terms or self.unreadable_custom_terms),
        }
        return trov_fields_problem(
            self.extra_fields, given, self.disclaimer, self.limitation
        )

    def extra_fields_problem(self) -> str | None:
        """Return what is wrong with the keys in :attr:`extra_fields`, or
        ``None``; see :func:`extra_fields_problem`."""
        return extra_fields_problem(self.extra_fields)

    @staticmethod
    def _resolve_profile_id(profile: dict[str, Any], trs_id: str | None) -> str:
        """Pick the TRS ``@id`` for *profile* and check that it conforms.

        An identifier the caller or profile states explicitly is validated
        rather than quietly replaced, so a non-conforming one is reported
        instead of being papered over by the fallback.
        """
        if trs_id is not None:
            return validate_trs_id(trs_id, "TRS @id")
        if "@id" in profile:
            return validate_trs_id(profile["@id"], "TRS profile @id")
        # A TRS's URL already identifies it globally.
        url = profile.get("schema:url")
        if url is not None and is_conforming_trs_id(url):
            return url
        return UNIDENTIFIED_TRS_ID

    # ------------------------------------------------------------------
    # JSON-LD serialisation
    # ------------------------------------------------------------------

    def to_jsonld(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "@id": self.trs_id,
            "@type": ["trov:TrustedResearchSystem", "schema:Organization"],
        }
        # Merge extra (vendor) fields first so typed fields can override
        result.update(self.extra_fields)
        # A null one means nothing (see _read_trov_terms), and would stand
        # in for a property the TRS does not have.
        for term in _TROV_FIELDS:
            if term in result and result[term] is None:
                del result[term]
        result["trov:hasCapability"] = [
            *(cap.to_jsonld() for cap in self.capabilities),
            *self.unreadable_capabilities,
        ]
        if self.procedures or self.unreadable_procedures:
            result["trov:hasOperatingProcedure"] = [
                *(procedure.to_jsonld() for procedure in self.procedures),
                *self.unreadable_procedures,
            ]
        if self.custom_terms or self.unreadable_custom_terms:
            result["trov:customTerm"] = [
                *(term.to_jsonld() for term in self.custom_terms),
                *self.unreadable_custom_terms,
            ]
        if self.name:
            result["schema:name"] = self.name
        if self.description:
            result["schema:description"] = self.description
        if self.public_key is not None:
            result["trov:publicKey"] = self.public_key
        if self.disclaimer is not None:
            result["trov:disclaimer"] = self.disclaimer
        if self.limitation is not None:
            result["trov:limitation"] = self.limitation
        return result

    @classmethod
    def from_jsonld(cls, data: dict[str, Any]) -> "TrustedResearchSystem":
        """Deserialise from a JSON-LD TRS dict (``trov:wasAssembledBy`` value).

        Args:
            data: Dict with ``@id``, optional ``schema:name``, etc.

        Returns:
            :class:`TrustedResearchSystem` instance.
        """
        values, read = _read_trov_terms(data)
        capability_entries = as_list(values.get("trov:hasCapability"))
        capabilities = [
            TRSCapability.from_jsonld(cap)
            for cap in capability_entries
            if isinstance(cap, dict)
        ]
        entries = as_list(values.get("trov:hasOperatingProcedure"))
        procedures = [
            OperatingProcedure.from_jsonld(entry)
            for entry in entries
            if isinstance(entry, dict)
        ]
        term_entries = as_list(values.get("trov:customTerm"))
        extra = {
            k: v for k, v in data.items() if k not in _KNOWN_TRS_KEYS and k not in read
        }
        return cls(
            # Read as-is: declarations predating this rule carry a bare
            # "trs", and they must stay loadable.
            trs_id=data.get("@id", UNIDENTIFIED_TRS_ID),
            name=data.get("schema:name", ""),
            description=data.get("schema:description", ""),
            public_key=values.get("trov:publicKey"),
            capabilities=capabilities,
            procedures=procedures,
            custom_terms=[
                CustomTerm.from_jsonld(entry)
                for entry in term_entries
                if isinstance(entry, dict)
            ],
            unreadable_capabilities=[
                c for c in capability_entries if not isinstance(c, dict)
            ],
            unreadable_procedures=[e for e in entries if not isinstance(e, dict)],
            unreadable_custom_terms=[
                e for e in term_entries if not isinstance(e, dict)
            ],
            type_as_written=data.get("@type"),
            # Read as written; save() reports a value that is not a string.
            disclaimer=values.get("trov:disclaimer"),
            limitation=values.get("trov:limitation"),
            extra_fields=extra,
        )
