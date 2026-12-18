"""TransparentResearchObject root model.

This is the top-level object that maps directly to the ``tro`` node in the
JSON-LD ``@graph`` and owns all other model objects.
"""

from __future__ import annotations

import datetime
import json
import pathlib
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from packaging.version import InvalidVersion, Version

from ._base import TROVModel, aware_now, ensure_aware
from .agent import ORGANIZATION, Agent
from .arrangement import ArtifactArrangement
from .attribute import TROAttribute
from .composition import ArtifactComposition
from .hashing import Hasher
from .performance import (
    ArrangementBinding,
    PerformanceAttribute,
    TrustedResearchPerformance,
)
from .trs import (
    EXAMPLE_CAPABILITY_ID,
    TrustedResearchSystem,
    capability_named_as_custom_term,
    custom_type_problem,
    duplicate_capability_id,
    duplicate_custom_term_id,
    duplicate_procedure_id,
    iri_prefix,
    validate_capability_id,
    validate_trs_id,
)
from .tsa import TimeStampingAuthority
from .vocabulary import (
    TROV_NAMESPACE,
    TROV_VOCABULARY_VERSION,
    CORE_CONTEXT,
    compact_trov,
    encloses_reserved,
    expand_iri,
    is_reserved_iri,
    is_trov_term,
    trov_key_problem,
    trov_keys,
    validate_trov_types,
)

#: For the declarations this release cannot read, the release they need:
#: one older than the first that wrote the next TROV version.
_READ_BY_RELEASES_BEFORE = [
    (Version("0.1"), "0.3.0"),
    (Version("0.2"), "0.8.0"),
]


#: The signing mechanism TROV predefines for a detached GPG signature.
GPG_SIGNING = "trov:GPGSigning"

_JSONLD_CONTEXT = CORE_CONTEXT


def validate_extra_context(extra_context: dict[str, Any]) -> None:
    """Check that *extra_context* only adds prefixes and terms of its own.

    The ``trov`` prefix in particular has to stay the namespace of the
    version in ``trov:vocabularyVersion``, or the declaration disagrees with
    itself and can no longer be read.

    tro-utils checks what keys mean by expanding them (see
    :func:`~tro_utils.models.vocabulary.expand_iri`) against the core
    prefixes, so no other entry may change what a key can expand to.  Each
    entry is checked by what it expands to under the whole context, not by
    how it is spelled:

    * none may define a keyword, such as ``@vocab``, but ``@base``, which
      only resolves relative ``@id`` values, and which the TRACE
      Specification's own example gives;
    * none may redefine a term of the ``rdf``, ``rdfs``, ``schema`` or
      ``trov`` vocabularies, such as ``trov:hasCapability`` or
      ``rdf:type``, however the term is written;
    * none may stand for a keyword (``"kind": "@type"``), for a namespace
      or term of those vocabularies (``"tv": "trov:"``, ``"r":
      "http://www.w3.org/1999/02/22-rdf-syntax-ns#"``), or for part of one
      (``"w3": "http://www.w3.org/"``, under which
      ``w3:1999/02/22-rdf-syntax-ns#type`` is ``rdf:type``);
    * a term definition given as a node may give only ``@id`` and an
      ``@type`` that is not a keyword other than ``@id``: ``@reverse``,
      ``@container`` or ``"@type": "@json"`` change what the values mean.

    Raises:
        ValueError: Naming the entry and why it is refused.
    """
    context = {**_JSONLD_CONTEXT, **extra_context}
    for term, definition in extra_context.items():
        if term == "@base" and isinstance(definition, str):
            continue
        if term.startswith("@"):
            raise ValueError(f"The extra context cannot define the keyword {term!r}")
        if term in _JSONLD_CONTEXT:
            if definition != _JSONLD_CONTEXT[term]:
                raise ValueError(
                    f"The {term!r} prefix is reserved for "
                    f"{_JSONLD_CONTEXT[term]!r} and cannot be mapped to "
                    f"{definition!r}"
                )
            continue
        # What the term would mean were it not defined here.
        without = {k: v for k, v in context.items() if k != term}
        if is_reserved_iri(expand_iri(term, without)):
            raise ValueError(
                f"The extra context cannot redefine {term!r}: terms of the "
                f"rdf, rdfs, schema and trov vocabularies keep their meaning"
            )
        target = definition
        if isinstance(definition, dict):
            extra_keys = sorted(set(definition) - {"@id", "@type"})
            datatype = definition.get("@type")
            if extra_keys or (
                datatype is not None
                and (
                    not isinstance(datatype, str)
                    or (datatype.startswith("@") and datatype != "@id")
                )
            ):
                raise ValueError(
                    f"{term!r} cannot be defined as {definition!r}: a term "
                    f"definition may give only @id and an @type that is a "
                    f"datatype or @id"
                )
            target = definition.get("@id")
            if target is None:
                continue
        if not isinstance(target, str):
            raise ValueError(f"{term!r} cannot be mapped to {target!r}")
        expanded = expand_iri(target, without)
        if expanded.startswith("@"):
            raise ValueError(
                f"{term!r} cannot be mapped to {target!r}: keywords are "
                f"written as themselves, as tro-utils checks keys as written"
            )
        if is_reserved_iri(expanded) or encloses_reserved(expanded):
            raise ValueError(
                f"{term!r} cannot be mapped to {target!r}: terms of the "
                f"rdf, rdfs, schema and trov vocabularies are written under "
                f"those prefixes or in full"
            )


def _free_id(prefix: str, taken: set[str]) -> str:
    """Return ``prefix/N`` for the smallest ``N`` not below ``len(taken)``
    that is not *taken*.

    A loaded declaration's ids need not run from 0 to n-1, and in RDF two
    nodes with one ``@id`` are one node, so a new one skips any id in use.
    Starting at ``len(taken)`` keeps the ids of a declaration without gaps
    as they always were.
    """
    n = len(taken)
    while f"{prefix}/{n}" in taken:
        n += 1
    return f"{prefix}/{n}"


def _warranting_capability(attribute_type: str) -> str | None:
    """Return the capability type TROV pairs with a TRO attribute type.

    ``None`` for ``trov:IdentifiesAllInputData``, which TROV warrants by
    performance attributes only.
    """
    from tro_utils import TROAttributeType, TROVCapability

    try:
        return TROVCapability.translate(TROAttributeType(attribute_type)).value
    except ValueError:
        return None


def _parse_creator(raw: Any) -> Agent | None:
    """Parse a ``schema:creator`` value, or ``None`` when absent.

    ``None`` lets :class:`TransparentResearchObject` fall back to the TRS.
    A list (schema.org permits several creators) keeps only the first entry;
    multiple creators are not modelled.
    """
    if isinstance(raw, list):
        raw = raw[0] if raw else None
    if raw is None or raw == "":
        return None
    return Agent.coerce(raw)


@dataclass
class TransparentResearchObject(TROVModel):
    """Root object representing a full Transparent Research Object (TRO)."""

    tro_id: str = "tro"
    name: str = "Some TRO"
    description: str = "Some description"
    # An Agent, a JSON-LD agent dict, or a bare name (treated as an
    # organization).  None mirrors the TRS -- see _set_creator.
    creator: Agent | dict | str | None = None
    date_created: datetime.datetime = field(default_factory=aware_now)
    trs: TrustedResearchSystem = field(default_factory=TrustedResearchSystem)
    tsa: TimeStampingAuthority | None = None
    # The mechanism the TRO is signed with, e.g. GPG_SIGNING; None until it
    # is signed.
    signing_mechanism: str | None = None
    created_with_name: str | None = None
    created_with_version: str | None = None
    composition: ArtifactComposition = field(default_factory=ArtifactComposition)
    arrangements: list[ArtifactArrangement] = field(default_factory=list)
    performances: list[TrustedResearchPerformance] = field(default_factory=list)
    attributes: list[TROAttribute] = field(default_factory=list)
    extra_context: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        # ``schema:dateCreated`` must be unambiguous; a naive value is read as
        # local wall-clock time.  See ``ensure_aware``.
        self.date_created = ensure_aware(self.date_created)
        # The creator setter could not see the TRS yet; see _set_creator.
        self._set_creator(self._creator)

    def _get_creator(self) -> Agent:
        """Return the creator, which is the TRS unless another was given."""
        if self._creator_is_trs():
            return self._creator_from_trs()
        return self._creator

    def _set_creator(self, value: Agent | dict | str | None) -> None:
        """Store *value* as the creator; ``None`` credits the TRS.

        ``schema:creator`` is an agent node, never a bare name.  A creator
        that just restates the TRS -- a reference to its ``@id``, or the full
        node earlier versions wrote -- is stored as ``None`` too, so that it
        keeps following the TRS when, say, its ``@id`` is corrected.
        """
        self._creator = None if value is None else Agent.coerce(value)
        # During __init__ the creator is set before the TRS.
        if "trs" in self.__dict__ and self._creator_is_trs():
            self._creator = None

    def _creator_from_trs(self) -> Agent:
        """Return the TRS as a ``schema:Organization`` creator.

        The TRS is already typed ``schema:Organization`` under
        ``trov:wasAssembledBy``, so reference it by the same ``@id``.
        """
        return Agent(
            name=self.trs.name or "TRO utils",
            agent_type=ORGANIZATION,
            agent_id=self.trs.trs_id or None,
        )

    def _creator_is_trs(self) -> bool:
        """Return ``True`` when the creator is the TRS that assembled this TRO.

        A bare reference to the TRS ``@id`` counts; so does a full node that
        says no more than :meth:`_creator_from_trs` would.
        """
        creator = self._creator
        if creator is None:
            return True
        if not creator.agent_id or creator.agent_id != self.trs.trs_id:
            return False
        bare_ref = not creator.name and not creator.extra_fields
        return bare_ref or creator == self._creator_from_trs()

    def _creator_to_jsonld(self) -> dict[str, Any]:
        """Return ``schema:creator``: a reference when the creator is the TRS.

        ``trov:wasAssembledBy`` already defines the TRS, and defining it a
        second time here would define one node in two places.
        """
        creator = self.creator
        if self._creator_is_trs() and creator.agent_id:
            return {"@id": creator.agent_id}
        return creator.to_jsonld()

    def _validate_creator(self) -> None:
        """Check that a creator sharing the TRS ``@id`` describes the TRS.

        Raises:
            ValueError: If the creator carries the TRS ``@id`` but a different
                name, type or other fields.
        """
        creator = self._creator
        if not self._creator_is_trs() and creator.agent_id == self.trs.trs_id:
            raise ValueError(
                f"schema:creator has the TRS @id {creator.agent_id!r} but "
                "describes a different agent; give it another @id, or leave "
                "the creator unset to credit the TRS"
            )

    # ------------------------------------------------------------------
    # File I/O
    # ------------------------------------------------------------------

    @classmethod
    def load(cls, filepath: str | pathlib.Path) -> "TransparentResearchObject":
        """Deserialise a TRO from a JSON-LD file on disk.

        Args:
            filepath: Path to the ``.jsonld`` file.

        Returns:
            :class:`TransparentResearchObject` instance.

        Raises:
            RuntimeError: If the file was created with an incompatible vocabulary version.
        """
        with open(filepath) as f:
            raw = json.load(f)
        return cls.from_jsonld(raw)

    def save(self, filepath: str | pathlib.Path) -> None:
        """Serialise this TRO to a JSON-LD file on disk.

        A declaration predating the TRS identifier rule loads fine but cannot
        be written back out until its TRS carries a conforming ``@id``, so
        that nothing non-conforming is written from here on.

        Args:
            filepath: Destination path (will be created/overwritten).

        Raises:
            ValueError: If the TRS ``@id``, a capability ``@id``, or a
                performance attribute's ``trov:warrantedBy`` does not conform,
                if the TRS, a capability, an operating procedure or a custom
                term has a key beside its typed fields that it cannot carry
                (see :func:`~tro_utils.models.trs.refused_extra_keys`), if a capability or attribute has a
                ``trov:`` type TROV does not define for it, if a capability or performance attribute
                has a type of the TRS's own that the TRS does not declare
                under ``trov:customTerm``, or a custom term does not
                conform, if an operating procedure does not
                conform or a performance's ``trov:procedure`` names none of
                the TRS's, if the TRS's ``trov:disclaimer`` or
                ``trov:limitation`` does not conform, if the extra context
                rebinds a reserved prefix, or the creator claims the TRS
                ``@id`` for another agent.  See
                :func:`~tro_utils.models.trs.validate_trs_id` and
                :func:`~tro_utils.models.trs.validate_capability_id`.
        """
        validate_trs_id(self.trs.trs_id, "TRS @id")
        # First: a property given twice is read as not given, and the
        # checks below would report its absence instead.
        self._validate_trs_fields()
        self._validate_capability_references()
        self._validate_trov_types()
        self._validate_custom_types()
        self._validate_performance_attribute_warrants()
        self._validate_attribute_warrants()
        self._validate_procedures()
        validate_extra_context(self.extra_context)
        self._validate_creator()
        # The signature covers the LF-terminated serialization, so keep it
        # byte-for-byte on disk on every platform.
        with open(filepath, "w", newline="\n") as f:
            json.dump(self.to_jsonld(), f, indent=2, sort_keys=True)

    def _validate_capability_references(self) -> None:
        """Check that capabilities, and the warrants pointing at them, conform.

        A capability belongs to the TRS rather than to this declaration, so
        both its own ``@id`` and every ``trov:warrantedBy`` that refers to it
        have to name it the same way in any document -- a relative id resolves
        against whichever document happens to contain it.
        """
        if self.trs.unreadable_capabilities:
            raise ValueError(
                f"trov:hasCapability entry "
                f"{self.trs.unreadable_capabilities[0]!r} is not a node, such as "
                f'{{"@id": "{EXAMPLE_CAPABILITY_ID}", '
                f'"@type": "trov:CanProvideInternetIsolation"}}'
            )
        for capability in self.trs.capabilities:
            validate_capability_id(
                capability.capability_id,
                f"capability @id for {capability.capability_type!r}",
            )
            problem = capability.extra_fields_problem()
            if problem is not None:
                raise ValueError(problem)
        duplicate = duplicate_capability_id(self.trs.capabilities)
        if duplicate is not None:
            raise ValueError(
                f"The TRS declares capability {duplicate!r} more than once"
            )
        for performance in self.performances:
            for attribute in performance.attributes:
                problem = attribute.warrant_problem()
                if problem is not None:
                    raise ValueError(problem)
                validate_capability_id(
                    attribute.warranted_by_id,
                    f"trov:warrantedBy of {attribute.attribute_id!r}",
                )

    def _validate_trov_types(self) -> None:
        """Check that every ``trov:`` capability and attribute type is one
        TROV defines for its role.

        A declaration written before the enums matched TROV -- one recording
        ``trov:CanDetectInternetAccess``, or ``trov:InputsExcluded`` on a
        performance -- loads, but is not saved as if it were valid.  Types
        under another prefix are checked by :meth:`_validate_custom_types`.
        """
        from tro_utils import TROAttributeType, TROVCapability, TRPAttribute

        typed = [
            ("capability", TROVCapability, cap.capability_type)
            for cap in self.trs.capabilities
        ]
        typed += [
            ("performance attribute", TRPAttribute, attr.attribute_type)
            for perf in self.performances
            for attr in perf.attributes
        ]
        typed += [
            ("TRO attribute", TROAttributeType, attr.attribute_type)
            for attr in self.attributes
        ]
        for role, defined, type_ in typed:
            validate_trov_types(type_, defined, role)

    def _validate_custom_types(self) -> None:
        """Check the TRS's ``trov:customTerm`` entries, that every
        capability and performance attribute type not TROV's is declared
        there, as a profile is checked when it loads, and that every TRO
        attribute type is TROV's, as TROV gives no way to declare one.

        Raises:
            ValueError: If a custom term does not conform, two share an
                ``@id``, a type of the TRS's own is not declared as one its
                node may have (see
                :func:`~tro_utils.models.trs.custom_type_problem`), or a TRO
                attribute type is not TROV's.
        """
        if self.trs.unreadable_custom_terms:
            raise ValueError(
                f"trov:customTerm entry {self.trs.unreadable_custom_terms[0]!r} "
                f"is not a node, such as "
                f'{{"@id": "mytrs:CanProvideAuditLogging", '
                f'"rdfs:subClassOf": {{"@id": "trov:TRSCapabilityType"}}}}'
            )
        for term in self.trs.custom_terms:
            term.validate()
        duplicate = duplicate_custom_term_id(self.trs.custom_terms)
        if duplicate is not None:
            raise ValueError(
                f"The TRS declares custom term {duplicate!r} more than once"
            )
        clash = capability_named_as_custom_term(
            self.trs.capabilities, self.trs.custom_terms
        )
        if clash is not None:
            raise ValueError(
                f"Capability {clash!r} has the @id of a custom term the TRS "
                f"declares"
            )
        typed = [
            (cap.capability_id, "capability", cap.capability_type)
            for cap in self.trs.capabilities
        ]
        typed += [
            (attr.attribute_id, "performance attribute", attr.attribute_type)
            for perf in self.performances
            for attr in perf.attributes
        ]
        for id_, role, type_ in typed:
            problem = custom_type_problem(type_, role, self.trs.custom_terms)
            if problem is not None:
                raise ValueError(f"{id_}: {problem}")
        for attr in self.attributes:
            if not is_trov_term(attr.attribute_type):
                raise ValueError(
                    f"{attr.attribute_id}: {attr.attribute_type!r} is not a "
                    f"TRO attribute type; TROV defines them all, and gives no "
                    f"way to declare one of the TRS's own"
                )

    # ------------------------------------------------------------------
    # High-level mutation helpers
    # ------------------------------------------------------------------

    def add_arrangement(
        self,
        directory: str | pathlib.Path,
        comment: str | None = None,
        ignore_dirs: list[str] | None = None,
        resolve_symlinks: bool = True,
        hasher: Hasher | None = None,
    ) -> ArtifactArrangement:
        """Scan *directory* and add a new arrangement (updating the composition).

        Args:
            directory: Directory to scan.
            comment: Human-readable label for this arrangement snapshot.
            ignore_dirs: Directory names to exclude (default: ``[".git"]``).
            resolve_symlinks: Whether to follow symlinks.
            hasher: Decides which hashes to compute for each file (default:
                sha256 only).

        Returns:
            The newly created :class:`ArtifactArrangement`.
        """
        arrangement_id = _free_id(
            "arrangement", {arr.arrangement_id for arr in self.arrangements}
        )
        arrangement = ArtifactArrangement.from_directory(
            directory=directory,
            composition=self.composition,
            arrangement_id=arrangement_id,
            comment=comment,
            ignore_dirs=ignore_dirs,
            resolve_symlinks=resolve_symlinks,
            hasher=hasher,
        )
        self.arrangements.append(arrangement)
        return arrangement

    def add_arrangement_from_snapshot(
        self,
        filepath: str | pathlib.Path,
        comment: str | None = None,
    ) -> ArtifactArrangement:
        """Load a pre-computed arrangement snapshot and merge it into this TRO.

        Artifacts in the snapshot are merged into the existing composition by
        content hash, avoiding duplicate entries.

        Args:
            filepath: Path to a JSON-LD snapshot file produced by
                :meth:`~tro_utils.models.arrangement.ArtifactArrangement.save_snapshot`.
            comment: Override the comment stored in the snapshot file.

        Returns:
            The newly added :class:`ArtifactArrangement`.
        """
        arrangement_id = _free_id(
            "arrangement", {arr.arrangement_id for arr in self.arrangements}
        )
        arrangement = ArtifactArrangement.load_snapshot(
            filepath=filepath,
            target_composition=self.composition,
            arrangement_id=arrangement_id,
            comment=comment,
        )
        self.arrangements.append(arrangement)
        return arrangement

    def add_performance(
        self,
        start_time: datetime.datetime,
        end_time: datetime.datetime,
        comment: str | None = None,
        accessed_arrangement: "str | tuple[str, str | None] | list[str | tuple[str, str | None]] | None" = None,
        modified_arrangement: "str | tuple[str, str | None] | list[str | tuple[str, str | None]] | None" = None,
        attrs: list | None = None,
        extra_attributes: dict[str, Any] | None = None,
        procedure: str | None = None,
        command: str | None = None,
    ) -> TrustedResearchPerformance:
        """Record a new performance (execution run).

        Mirrors the logic of ``TRO.add_performance`` in ``tro_utils.py``.

        Args:
            start_time: When execution started.
            end_time: When execution ended.
            comment: Human-readable description.
            accessed_arrangement: Input arrangement(s).  Each item may be a
                bare ``@id`` string or a ``(arrangement_id, mount_path)`` tuple.
                A single value or a list is accepted.
            modified_arrangement: Output arrangement(s).  Same flexible input
                as *accessed_arrangement*.
            attrs: The performance attributes to record.  Each is a
                :class:`~tro_utils.TRPAttribute` member or its value, or a
                type of the TRS's own declared under ``trov:customTerm`` as
                a subclass of ``trov:TRPAttributeType``; or a ``(type,
                capability_id)`` tuple naming the TRS capability that
                warrants it.  A TROV type is warranted by default by the
                first capability of the type TROV pairs with it; a custom
                type has no default.
            extra_attributes: Additional raw key/value pairs to merge into the
                performance JSON-LD (for forward compatibility).
            procedure: The ``@id`` of the TRS's operating procedure the
                performance followed, recorded as ``trov:procedure``.
            command: The command that started the performance, as one
                string, recorded as ``trov:command``.

        Returns:
            The newly created :class:`TrustedResearchPerformance`.

        Raises:
            ValueError: If the TRS's TROV properties do not conform, if a
                referenced arrangement does not exist, if a required TRS
                capability is missing, if an attribute type is neither
                TROV's nor declared by the TRS, if a custom type is given
                no warrant, if a warrant is not a capability of the TRS
                of the type TROV pairs with the attribute, if *procedure*
                is not an operating procedure of the TRS, or if *command*
                is not a string.
        """
        from tro_utils import (
            TRPAttribute,
            TROVCapability,
        )  # avoid circular at module level

        # A capability or procedure given twice is read as absent; say so
        # rather than that it is missing.
        self._validate_trs_fields()
        if attrs is None:
            attrs = []
        if extra_attributes is None:
            extra_attributes = {}

        def _normalise_refs(value: Any) -> list[tuple[str, str | None]]:
            """Accept str | (str, str|None) | list[...] | None → list[(arrangement_id, path)]."""
            if value is None:
                return []
            if isinstance(value, (str, tuple)):
                value = [value]
            return [item if isinstance(item, tuple) else (item, None) for item in value]

        for key in extra_attributes:
            # However it is written, or it would stand beside the checked one.
            term = compact_trov(key)
            if term in ("trov:procedure", "trov:command"):
                raise ValueError(
                    f"Give {term} as {term[len('trov:'):]}, not in extra_attributes"
                )
        if procedure is not None:
            procedure = self._resolve_procedure(procedure)
        if command is not None and not isinstance(command, str):
            raise ValueError(f"trov:command is one string; got {command!r}")

        accessed_refs = _normalise_refs(accessed_arrangement)
        modified_refs = _normalise_refs(modified_arrangement)

        available_ids = {arr.arrangement_id for arr in self.arrangements}

        for arr_id, _ in accessed_refs:
            if arr_id not in available_ids:
                raise ValueError(
                    f"Arrangement {arr_id!r} does not exist. "
                    f"Available: {sorted(available_ids)}"
                )
        for arr_id, _ in modified_refs:
            if arr_id not in available_ids:
                raise ValueError(
                    f"Arrangement {arr_id!r} does not exist. "
                    f"Available: {sorted(available_ids)}"
                )

        performance_id = _free_id(
            "trp", {perf.performance_id for perf in self.performances}
        )

        # Build ArrangementBinding objects with auto-generated IDs.  A single
        # counter across both lists keeps IDs unique within the performance.
        binding_idx = 0
        accessed_bindings: list[ArrangementBinding] = []
        for arr_id, path in accessed_refs:
            accessed_bindings.append(
                ArrangementBinding(
                    binding_id=f"{performance_id}/binding/{binding_idx}",
                    arrangement_id=arr_id,
                    path=path,
                )
            )
            binding_idx += 1

        modified_bindings: list[ArrangementBinding] = []
        for arr_id, path in modified_refs:
            modified_bindings.append(
                ArrangementBinding(
                    binding_id=f"{performance_id}/binding/{binding_idx}",
                    arrangement_id=arr_id,
                    path=path,
                )
            )
            binding_idx += 1

        performance_attributes: list[PerformanceAttribute] = []
        for i, attr in enumerate(attrs):
            warrant = None
            if isinstance(attr, tuple):
                if len(attr) != 2:
                    raise ValueError(
                        f"Performance attribute {attr!r} is not a type or a "
                        f"(type, capability_id) tuple"
                    )
                attr, warrant = attr
            # An enum member is checked too: a TROAttributeType describes
            # the TRO as a whole, not a performance.
            value = compact_trov(attr.value if isinstance(attr, Enum) else attr)
            if is_trov_term(value):
                if value not in TRPAttribute:
                    raise ValueError(
                        f"{value!r} is not a performance attribute type; TROV "
                        f"defines {', '.join(TRPAttribute.values)}"
                    )
                warranting = TROVCapability.translate(TRPAttribute(value)).value
                capability_ids = self._capability_ids_of_type(warranting)
                if not capability_ids:
                    raise ValueError(
                        f"Capability {warranting!r} required for attribute "
                        f"{value!r} but not present in TRS capabilities: "
                        f"{[cap.capability_id for cap in self.trs.capabilities]}"
                    )
            else:
                problem = custom_type_problem(
                    value, "performance attribute", self.trs.custom_terms
                )
                if problem is not None:
                    raise ValueError(problem)
                if warrant is None:
                    raise ValueError(
                        f"{value!r} is a performance attribute type of the "
                        f"TRS's own, which TROV pairs with no capability; "
                        f"name the TRS capability that warrants it"
                    )
                warranting = None
                capability_ids = [cap.capability_id for cap in self.trs.capabilities]
            if warrant is not None:
                if warrant not in capability_ids:
                    if warranting is not None and (
                        warrant in self._capabilities_by_id()
                    ):
                        raise ValueError(
                            f"{warrant!r} is not a {warranting!r} capability, "
                            f"which is what warrants {value!r}"
                        )
                    raise ValueError(
                        f"{warrant!r} is not a capability of the TRS; it "
                        f"declares "
                        f"{[cap.capability_id for cap in self.trs.capabilities]}"
                    )
                capability_ids = [warrant]
            performance_attributes.append(
                PerformanceAttribute(
                    attribute_id=f"{performance_id}/attribute/{i}",
                    attribute_type=value,
                    warranted_by_id=capability_ids[0],
                )
            )

        trp = TrustedResearchPerformance(
            performance_id=performance_id,
            comment=comment or "Some performance",
            conducted_by_id=self.trs.trs_id,
            started_at=start_time,
            ended_at=end_time,
            accessed_arrangements=accessed_bindings,
            contributed_to_arrangements=modified_bindings,
            attributes=performance_attributes,
            procedure_id=procedure,
            command=command,
        )

        if extra_attributes:
            trp.extra_attributes = extra_attributes

        self.performances.append(trp)
        return trp

    def add_attribute(
        self,
        attr: Any,
        warranted_by: str | list[str] | None = None,
    ) -> TROAttribute:
        """Record a transparency claim about the TRO as a whole.

        Each TRO attribute type but ``trov:IdentifiesAllInputData`` is
        warranted by a TRS capability of the type TROV pairs with it (see
        :class:`~tro_utils.TROAttributeType`); that one is warranted by
        attributes of the TRO's performances.

        Args:
            attr: A :class:`~tro_utils.TROAttributeType` member, or its value.
            warranted_by: The ``@id`` of each TRS capability or performance
                attribute of this TRO that warrants the claim.  By default,
                the TRS capability of the type paired with *attr*; there is no
                default for ``trov:IdentifiesAllInputData``.

        Returns:
            The newly created :class:`TROAttribute`.

        Raises:
            ValueError: If the TRS's TROV properties do not conform, if
                *attr* is not a TRO attribute type, if a warrant is
                neither a capability of the TRS nor a performance attribute of
                this TRO, if a warrant is not of the kind TROV names for
                *attr*, or if no warrant is given or found.
        """
        from tro_utils import TROAttributeType

        # A capability given twice is read as absent; say so rather than
        # that it is missing.
        self._validate_trs_fields()
        value = compact_trov(attr.value if isinstance(attr, Enum) else attr)
        if value not in TROAttributeType:
            raise ValueError(
                f"{value!r} is not a TRO attribute type; TROV defines "
                f"{', '.join(TROAttributeType.values)}"
            )

        if warranted_by is None:
            warranting = _warranting_capability(value)
            if warranting is None:
                performance_attributes = sorted(self._performance_attribute_ids())
                raise ValueError(
                    f"{value!r} is warranted by attributes of the TRO's "
                    f"performances; name them. Recorded: {performance_attributes}"
                )
            warranted_by = self._capability_ids_of_type(warranting)[:1]
            if not warranted_by:
                raise ValueError(
                    f"Capability {warranting!r} required for attribute "
                    f"{value!r} but not present in TRS capabilities: "
                    f"{sorted(cap.capability_id for cap in self.trs.capabilities)}"
                )
        elif isinstance(warranted_by, str):
            warranted_by = [warranted_by]
        # One named twice is recorded once.
        warranted_by = list(dict.fromkeys(warranted_by))
        self._check_attribute_warrants(value, warranted_by)

        attribute = TROAttribute(
            attribute_id=_free_id(
                "tro/attribute", {attr.attribute_id for attr in self.attributes}
            ),
            attribute_type=value,
            warranted_by_ids=warranted_by,
        )
        self.attributes.append(attribute)
        return attribute

    def _resolve_procedure(self, procedure: str) -> str:
        """Return the ``@id`` of the TRS's operating procedure *procedure*.

        A procedure ``@id`` is never a TROV term, so it has one spelling
        and is matched as written.

        Raises:
            ValueError: If the TRS declares no such procedure.
        """
        for declared in self.trs.procedures:
            if declared.procedure_id == procedure:
                return declared.procedure_id
        raise ValueError(
            f"{procedure!r} is not an operating procedure of the TRS; it "
            f"declares {[p.procedure_id for p in self.trs.procedures]}"
        )

    def _validate_trs_fields(self) -> None:
        """Check how the TRS gives its TROV properties, and its
        ``trov:disclaimer`` and ``trov:limitation``, as a profile is checked
        when it loads.

        Raises:
            ValueError: Naming every problem; see
                :func:`~tro_utils.models.trs.trov_fields_problem`.
        """
        # Every problem at once, so that each run does not report only one.
        problems = self.trs.problems({**_JSONLD_CONTEXT, **self.extra_context})
        if problems:
            raise ValueError(f"TRS {'; '.join(problems)}")

    def _validate_procedures(self) -> None:
        """Check the TRS's operating procedures, and each performance's
        ``trov:procedure`` and ``trov:command``, as :meth:`add_performance`
        does.

        A loaded declaration with a malformed procedure, two procedures
        with one ``@id``, a ``trov:procedure`` that is not a reference to
        one the TRS declares, or a ``trov:command`` that is not one string
        loads, but is not written back out as it is.

        Raises:
            ValueError: If any of these does not conform.
        """
        if self.trs.unreadable_procedures:
            raise ValueError(
                f"trov:hasOperatingProcedure entry "
                f"{self.trs.unreadable_procedures[0]!r} is not a node, such as "
                f'{{"@id": "https://trs.example.org/procedure", '
                f'"@type": "trov:OperatingProcedure"}}'
            )
        for procedure in self.trs.procedures:
            procedure.validate()
        duplicate = duplicate_procedure_id(self.trs.procedures)
        if duplicate is not None:
            raise ValueError(
                f"The TRS declares operating procedure {duplicate!r} more than once"
            )
        for performance in self.performances:
            typed = {
                "trov:procedure": performance.procedure_id,
                "trov:command": performance.command,
            }
            extra = performance.extra_attributes
            for term, value in typed.items():
                # Left in extra_attributes by from_jsonld: given twice or
                # under another TROV version, or else malformed.
                problem = trov_key_problem(extra, term, value is not None)
                keys = trov_keys(extra, term)
                if problem is None and keys:
                    value = extra[keys[0]]
                    if term == "trov:procedure":
                        problem = (
                            f"{term} value {value!r} is not one reference, such "
                            f'as {{"@id": "https://trs.example.org/procedure"}}'
                        )
                    else:
                        problem = f"{term} value {value!r} is not one string"
                if problem is not None:
                    raise ValueError(f"{performance.performance_id}: {problem}")
            if performance.procedure_id is not None:
                try:
                    self._resolve_procedure(performance.procedure_id)
                except ValueError as err:
                    raise ValueError(f"{performance.performance_id}: {err}") from err

    def _capability_ids_of_type(self, capability_type: str) -> list[str]:
        """Return the ``@id`` of each TRS capability of *capability_type*,
        a ``trov:`` name; a capability's type counts however it is written.
        """
        return [
            cap.capability_id
            for cap in self.trs.capabilities
            if compact_trov(cap.capability_type) == capability_type
        ]

    def _performance_attribute_ids(self) -> set[str]:
        """Return the ``@id`` of every performance attribute of this TRO."""
        return {
            attribute.attribute_id
            for performance in self.performances
            for attribute in performance.attributes
        }

    def _capabilities_by_id(self) -> dict[str, str]:
        """Return the type of each TRS capability, ``trov:`` compacted, by
        its ``@id``.

        A capability ``@id`` is never a TROV term (see
        :func:`~tro_utils.models.trs.validate_capability_id`), so it is
        written one way only and looked up as is.
        """
        return {
            cap.capability_id: compact_trov(cap.capability_type)
            for cap in self.trs.capabilities
        }

    def _check_attribute_warrants(
        self, attribute_type: str, warrants: list[str]
    ) -> None:
        """Check that *warrants* can warrant a TRO attribute of *attribute_type*.

        There must be at least one, and each must name a capability of the
        TRS, a performance attribute of this TRO, or a resource outside the
        declaration by an absolute IRI.  A reference naming nothing here --
        a relative ``@id``, or a TROV term -- is refused.

        *attribute_type* must be one TROV defines, as :meth:`add_attribute`
        and :meth:`save` check first.  At least one warrant must be the one
        TROV names for it: a capability of the type TROV pairs with
        it or, for ``trov:IdentifiesAllInputData``, a performance attribute
        of a type TROV defines.  A warrant TROV rules out -- a capability or
        performance attribute of a TROV type other than that -- is refused.
        Outside resources, and capabilities and performance attributes of the
        TRS's own types, may stand alongside: TROV says nothing about them.
        This is tro-utils' reading; the TRACE Specification allows several
        warrants without saying whether each must fit.

        Raises:
            ValueError: If *warrants* cannot warrant the attribute.
        """
        from tro_utils import TROVCapability, TRPAttribute

        if not warrants:
            raise ValueError(f"{attribute_type!r} needs at least one warrant")
        type_ = compact_trov(attribute_type)
        warranting = _warranting_capability(type_)
        capabilities = self._capabilities_by_id()
        performance_attributes = {
            attribute.attribute_id: compact_trov(attribute.attribute_type)
            for performance in self.performances
            for attribute in performance.attributes
        }
        fitting = False
        for warrant in warrants:
            if warrant in capabilities:
                if capabilities[warrant] not in TROVCapability:
                    continue
                if warranting is None:
                    raise ValueError(
                        f"{type_!r} is warranted by performance attributes, "
                        f"not by the capability {warrant!r}"
                    )
                if capabilities[warrant] != warranting:
                    raise ValueError(
                        f"{warrant!r} is not a {warranting!r} capability, "
                        f"which is what warrants {type_!r}"
                    )
                fitting = True
            elif warrant in performance_attributes:
                if performance_attributes[warrant] not in TRPAttribute:
                    continue
                if warranting is not None:
                    raise ValueError(
                        f"{type_!r} is warranted by a {warranting!r} "
                        f"capability, not by the performance attribute "
                        f"{warrant!r}"
                    )
                fitting = True
            elif iri_prefix(warrant) is None or is_trov_term(warrant):
                raise ValueError(
                    f"{warrant!r} is neither a capability of the TRS nor a "
                    f"performance attribute of this TRO, nor a resource "
                    f"outside it named by an absolute IRI"
                )
        if not fitting:
            if warranting is None:
                needed = "a performance attribute of this TRO"
            else:
                needed = f"a {warranting!r} capability of the TRS"
            raise ValueError(f"{type_!r} needs {needed} among its warrants")

    def _validate_performance_attribute_warrants(self) -> None:
        """Check each performance attribute's warrant, as
        :meth:`add_performance` does.

        It must be a capability of the TRS and, for a performance attribute
        type TROV defines, of the type TROV pairs with it -- a performance
        claiming ``trov:InternetAccessRecording`` is warranted by a
        ``trov:CanRecordInternetAccess`` capability.

        Raises:
            ValueError: If a performance attribute's warrant does not hold.
        """
        from tro_utils import TROVCapability, TRPAttribute

        capabilities = self._capabilities_by_id()
        for performance in self.performances:
            for attribute in performance.attributes:
                warrant = attribute.warranted_by_id
                if warrant not in capabilities:
                    raise ValueError(
                        f"{attribute.attribute_id}: {warrant!r} is not a "
                        f"capability of the TRS"
                    )
                type_ = compact_trov(attribute.attribute_type)
                if type_ not in TRPAttribute:
                    continue
                warranting = TROVCapability.translate(TRPAttribute(type_)).value
                if capabilities[warrant] != warranting:
                    raise ValueError(
                        f"{attribute.attribute_id}: {warrant!r} is not a "
                        f"{warranting!r} capability, which is what warrants "
                        f"{type_!r}"
                    )

    def _validate_attribute_warrants(self) -> None:
        """Check every TRO attribute's warrants, as :meth:`add_attribute` does.

        A declaration loaded with an empty ``trov:warrantedBy``, or one that
        points at nothing in it, is not written back out as it is.
        """
        for attribute in self.attributes:
            if attribute.unreadable_warrants:
                raise ValueError(
                    f"{attribute.attribute_id}: trov:warrantedBy value "
                    f"{attribute.unreadable_warrants[0]!r} is not a reference, "
                    f'such as {{"@id": "trp/0/attribute/0"}}'
                )
            try:
                self._check_attribute_warrants(
                    attribute.attribute_type, attribute.warranted_by_ids
                )
            except ValueError as err:
                raise ValueError(f"{attribute.attribute_id}: {err}") from err

    # ------------------------------------------------------------------
    # JSON-LD serialisation
    # ------------------------------------------------------------------

    def to_jsonld(self) -> dict[str, Any]:
        graph_node: dict[str, Any] = {
            "@id": self.tro_id,
            "@type": ["trov:TransparentResearchObject", "schema:CreativeWork"],
            "schema:creator": self._creator_to_jsonld(),
            "schema:dateCreated": ensure_aware(self.date_created).isoformat(),
            "schema:description": self.description,
            "schema:name": self.name,
            "trov:vocabularyVersion": str(TROV_VOCABULARY_VERSION),
            "trov:wasAssembledBy": self.trs.to_jsonld(),
            "trov:hasComposition": self.composition.to_jsonld(),
            "trov:hasArrangement": [arr.to_jsonld() for arr in self.arrangements],
            "trov:hasPerformance": [perf.to_jsonld() for perf in self.performances],
            "trov:hasAttribute": [attr.to_jsonld() for attr in self.attributes],
        }

        if self.tsa is not None:
            graph_node["trov:wasTimestampedBy"] = self.tsa.to_jsonld()

        # TROV predefines the signing mechanisms, so one is given by reference.
        if self.signing_mechanism is not None:
            graph_node["trov:signingMechanism"] = {"@id": self.signing_mechanism}

        if self.created_with_name or self.created_with_version:
            created_with: dict[str, Any] = {
                "@type": "schema:SoftwareApplication",
            }
            if self.created_with_name:
                created_with["schema:name"] = self.created_with_name
            if self.created_with_version:
                created_with["schema:softwareVersion"] = self.created_with_version
            graph_node["trov:createdWith"] = created_with

        # Merge any extra_attributes from performances (forward compat)
        for i, perf in enumerate(self.performances):
            extra = getattr(perf, "_extra_attributes", {})
            if extra:
                graph_node["trov:hasPerformance"][i].update(extra)

        return {
            "@context": {**_JSONLD_CONTEXT, **self.extra_context},
            "@graph": [graph_node],
        }

    @classmethod
    def from_jsonld(cls, data: dict[str, Any]) -> "TransparentResearchObject":
        """Deserialise a full TRO from its JSON-LD dict representation.

        Args:
            data: The top-level JSON-LD dict with ``@context`` and ``@graph``.

        Returns:
            :class:`TransparentResearchObject` instance.

        Raises:
            RuntimeError: If *data* has no ``@graph`` holding the TRO node, if
                the vocabulary version is not :data:`TROV_VOCABULARY_VERSION`,
                or if the ``trov`` prefix is not its namespace.
        """
        graph = data.get("@graph") if isinstance(data, dict) else None
        if not (isinstance(graph, list) and graph and isinstance(graph[0], dict)):
            raise RuntimeError(
                "Your TRO is not a TRO declaration: it needs an @graph whose "
                "first node is the TRO."
            )
        graph = graph[0]

        raw_context = data.get("@context", {})
        if isinstance(raw_context, list):
            # backward compat: merge list of dicts into a single dict
            merged: dict = {}
            for item in raw_context:
                if isinstance(item, dict):
                    merged.update(item)
            raw_context = merged
        extra_context = {
            k: v for k, v in raw_context.items() if k not in _JSONLD_CONTEXT
        }

        vocabulary_version = graph.get("trov:vocabularyVersion", "0.0.1")
        try:
            vocab_version = Version(vocabulary_version)
        except (InvalidVersion, TypeError):
            raise RuntimeError(
                "Your TRO declares no TRO vocabulary version this tro-utils "
                "can read: trov:vocabularyVersion must be a string such as "
                f"{str(TROV_VOCABULARY_VERSION)!r}, not {vocabulary_version!r}."
            ) from None
        for later_version, release in _READ_BY_RELEASES_BEFORE:
            if vocab_version < later_version:
                raise RuntimeError(
                    "Your TRO was created with an older version of the TRO "
                    "vocabulary. In order to properly parse it you need to use "
                    f"tro-utils < {release}."
                )
        if vocab_version > TROV_VOCABULARY_VERSION:
            raise RuntimeError(
                f"Your TRO was created with TROV {vocabulary_version}, a newer "
                f"version of the TRO vocabulary than this tro-utils reads "
                f"(TROV {TROV_VOCABULARY_VERSION}). Upgrade tro-utils to read it."
            )
        # The prefix has to say the same as trov:vocabularyVersion, or the
        # trov: terms are not the ones that version defines.
        namespace = raw_context.get("trov")
        if namespace != TROV_NAMESPACE:
            raise RuntimeError(
                f"Your TRO declares TROV {vocabulary_version}, but its trov "
                f"prefix is {namespace!r} rather than {TROV_NAMESPACE!r}."
            )

        # TRS
        trs = TrustedResearchSystem.from_jsonld(graph.get("trov:wasAssembledBy", {}))

        # TSA (optional)
        tsa: TimeStampingAuthority | None = None
        if "trov:wasTimestampedBy" in graph:
            tsa = TimeStampingAuthority.from_jsonld(graph["trov:wasTimestampedBy"])

        # Signing mechanism (optional): a reference, or a bare term as written
        # by hand, possibly wrapped in a one-element list.
        signing_mechanism = graph.get("trov:signingMechanism")
        if isinstance(signing_mechanism, list):
            signing_mechanism = signing_mechanism[0] if signing_mechanism else None
        if isinstance(signing_mechanism, dict):
            signing_mechanism = signing_mechanism.get("@id")

        # Composition
        composition = ArtifactComposition.from_jsonld(
            graph.get(
                "trov:hasComposition", {"@id": "composition/1", "trov:hasArtifact": []}
            )
        )

        # Arrangements
        raw_arrangements = graph.get("trov:hasArrangement", [])
        if isinstance(raw_arrangements, dict):
            raw_arrangements = [raw_arrangements]
        arrangements = [ArtifactArrangement.from_jsonld(a) for a in raw_arrangements]

        # Performances
        raw_performances = graph.get("trov:hasPerformance", [])
        if isinstance(raw_performances, dict):
            raw_performances = [raw_performances]
        performances = [
            TrustedResearchPerformance.from_jsonld(p) for p in raw_performances
        ]

        # TRO-level attributes
        raw_attributes = graph.get("trov:hasAttribute", [])
        if isinstance(raw_attributes, dict):
            raw_attributes = [raw_attributes]
        attributes = [TROAttribute.from_jsonld(a) for a in raw_attributes]

        # created_with (optional)
        created_with = graph.get("trov:createdWith", {})

        # date_created
        date_created_raw = graph.get("schema:dateCreated")
        if date_created_raw:
            try:
                # Timestamps without an offset are assumed to be local time.
                date_created = ensure_aware(
                    datetime.datetime.fromisoformat(date_created_raw)
                )
            except ValueError:
                date_created = aware_now()
        else:
            date_created = aware_now()

        return cls(
            tro_id=graph.get("@id", "tro"),
            name=graph.get("schema:name", ""),
            description=graph.get("schema:description", ""),
            creator=_parse_creator(graph.get("schema:creator")),
            date_created=date_created,
            trs=trs,
            tsa=tsa,
            signing_mechanism=signing_mechanism,
            created_with_name=created_with.get("schema:name"),
            created_with_version=created_with.get("schema:softwareVersion"),
            composition=composition,
            arrangements=arrangements,
            performances=performances,
            attributes=attributes,
            extra_context=extra_context,
        )


# ``creator`` reads back the TRS while unset, so it is a property over the
# dataclass field; assigned here so the field keeps its ``None`` default.
TransparentResearchObject.creator = property(  # type: ignore[assignment]
    TransparentResearchObject._get_creator, TransparentResearchObject._set_creator
)
