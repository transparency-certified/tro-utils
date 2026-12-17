"""TrustedResearchPerformance and PerformanceAttribute models."""

from __future__ import annotations

import datetime
from dataclasses import dataclass, field
from typing import Any

from .trs import EXAMPLE_CAPABILITY_ID
from .vocabulary import (
    as_list,
    null_trov_keys,
    read_trov_key,
    reference_id,
    single_type,
)
from ._base import TROVModel, ensure_aware


@dataclass
class ArrangementBinding(TROVModel):
    """Maps an arrangement to a specific mount path for a particular performance.

    An intermediate RDF object (``trov:ArrangementBinding``) that associates an
    :class:`~tro_utils.models.arrangement.ArtifactArrangement` with a mount path
    scoped to one :class:`TrustedResearchPerformance`, avoiding the ambiguity that
    arises when the same arrangement is mounted at different paths in different
    performances.

    Analogous to ``trov:ArtifactLocation`` for arrangements.
    """

    binding_id: str
    arrangement_id: str
    path: str | None = None

    # ------------------------------------------------------------------
    # JSON-LD serialisation
    # ------------------------------------------------------------------

    def to_jsonld(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "@id": self.binding_id,
            "@type": "trov:ArrangementBinding",
            "trov:arrangement": {"@id": self.arrangement_id},
        }
        if self.path is not None:
            result["trov:boundTo"] = self.path
        return result

    @classmethod
    def from_jsonld(cls, data: dict[str, Any]) -> "ArrangementBinding":
        return cls(
            binding_id=data["@id"],
            arrangement_id=data["trov:arrangement"]["@id"],
            path=data.get("trov:boundTo"),
        )


@dataclass
class PerformanceAttribute(TROVModel):
    """A single attribute of a :class:`TrustedResearchPerformance`.

    Warranted by exactly one :class:`~tro_utils.models.trs.TRSCapability`.
    """

    attribute_id: str
    attribute_type: str
    # The @id of the capability that warrants the claim; None when a loaded
    # declaration gives no warrant, or one that is not a reference.
    warranted_by_id: str | None
    # trov:warrantedBy as written in a loaded declaration, when it is not
    # one reference -- a bare string, say.  Kept so that save() reports it
    # rather than dropping it unseen.
    unreadable_warrant: Any = None

    # ------------------------------------------------------------------
    # JSON-LD serialisation
    # ------------------------------------------------------------------

    def warrant_problem(self) -> str | None:
        """Return why ``trov:warrantedBy`` is not one reference, or ``None``."""
        if self.warranted_by_id is not None:
            return None
        if self.unreadable_warrant is None:
            return (
                f"{self.attribute_id}: has no trov:warrantedBy; a performance "
                f"attribute is warranted by exactly one TRS capability"
            )
        return (
            f"{self.attribute_id}: trov:warrantedBy value "
            f"{self.unreadable_warrant!r} is not one reference, such as "
            f'{{"@id": "{EXAMPLE_CAPABILITY_ID}"}}'
        )

    def to_jsonld(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "@id": self.attribute_id,
            "@type": self.attribute_type,
        }
        if self.warranted_by_id is not None:
            result["trov:warrantedBy"] = {"@id": self.warranted_by_id}
        elif self.unreadable_warrant is not None:
            result["trov:warrantedBy"] = self.unreadable_warrant
        return result

    @classmethod
    def from_jsonld(cls, data: dict[str, Any]) -> "PerformanceAttribute":
        """Deserialise from a JSON-LD performance attribute dict.

        A ``trov:warrantedBy`` that is missing, or not one reference (see
        :func:`~tro_utils.models.vocabulary.reference_id`), loads, and is
        reported when the TRO is saved.
        """
        warrant = data.get("trov:warrantedBy")
        warranted_by_id = reference_id(warrant)
        return cls(
            attribute_id=data["@id"],
            attribute_type=single_type(data, "performance attribute", RuntimeError),
            warranted_by_id=warranted_by_id,
            unreadable_warrant=warrant if warranted_by_id is None else None,
        )


@dataclass
class TrustedResearchPerformance(TROVModel):
    """A record of a single execution run within a TRO."""

    performance_id: str
    comment: str = ""
    conducted_by_id: str = "trs"
    started_at: datetime.datetime | None = None
    ended_at: datetime.datetime | None = None
    accessed_arrangements: list[ArrangementBinding] = field(default_factory=list)
    contributed_to_arrangements: list[ArrangementBinding] = field(default_factory=list)
    attributes: list[PerformanceAttribute] = field(default_factory=list)
    # The @id of the TRS's operating procedure the performance followed.
    procedure_id: str | None = None
    # The command that started the performance, as one string.
    command: str | None = None
    extra_attributes: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        # Performance timestamps must be unambiguous; naive values are read as
        # local wall-clock time.  See ``ensure_aware``.
        self.started_at = ensure_aware(self.started_at)
        self.ended_at = ensure_aware(self.ended_at)

    # ------------------------------------------------------------------
    # JSON-LD serialisation
    # ------------------------------------------------------------------

    def to_jsonld(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "@id": self.performance_id,
            "@type": "trov:TrustedResearchPerformance",
            "rdfs:comment": self.comment,
            "trov:wasConductedBy": {"@id": self.conducted_by_id},
            "trov:hasPerformanceAttribute": [
                attr.to_jsonld() for attr in self.attributes
            ],
        }
        if self.started_at is not None:
            result["trov:startedAtTime"] = ensure_aware(self.started_at).isoformat()
        if self.ended_at is not None:
            result["trov:endedAtTime"] = ensure_aware(self.ended_at).isoformat()
        if self.procedure_id is not None:
            result["trov:procedure"] = {"@id": self.procedure_id}
        if self.command is not None:
            result["trov:command"] = self.command
        if len(self.accessed_arrangements) == 1:
            result["trov:accessedArrangement"] = self.accessed_arrangements[
                0
            ].to_jsonld()
        elif len(self.accessed_arrangements) > 1:
            result["trov:accessedArrangement"] = [
                ref.to_jsonld() for ref in self.accessed_arrangements
            ]
        if len(self.contributed_to_arrangements) == 1:
            result["trov:contributedToArrangement"] = self.contributed_to_arrangements[
                0
            ].to_jsonld()
        elif len(self.contributed_to_arrangements) > 1:
            result["trov:contributedToArrangement"] = [
                ref.to_jsonld() for ref in self.contributed_to_arrangements
            ]
        if self.extra_attributes:
            result.update(self.extra_attributes)
        return result

    @classmethod
    def from_jsonld(cls, data: dict[str, Any]) -> "TrustedResearchPerformance":
        """Deserialise from a JSON-LD performance dict.

        ``trov:procedure`` and ``trov:command`` are read under their
        ``trov:`` names or in full, and dropped when ``null``, as JSON-LD
        ignores them.  One that is not one reference, or not
        one string, or that is given under both names, is kept as written
        in :attr:`extra_attributes`, where ``save()`` reports it.

        Args:
            data: Dict with ``@id``, optional timing keys, arrangement refs, etc.

        Returns:
            :class:`TrustedResearchPerformance` instance.
        """

        def _parse_dt(value: str | None) -> datetime.datetime | None:
            """Parse an ISO 8601 timestamp, assuming local time if no offset."""
            if value is None:
                return None
            return ensure_aware(datetime.datetime.fromisoformat(value))

        attributes = [
            PerformanceAttribute.from_jsonld(attr)
            for attr in data.get("trov:hasPerformanceAttribute", [])
        ]

        def _parse_refs(value: Any) -> list[ArrangementBinding]:
            return [ArrangementBinding.from_jsonld(item) for item in as_list(value)]

        known_keys = {
            "@id",
            "@type",
            "rdfs:comment",
            "trov:wasConductedBy",
            "trov:hasPerformanceAttribute",
            "trov:startedAtTime",
            "trov:endedAtTime",
            "trov:accessedArrangement",
            "trov:contributedToArrangement",
        }

        procedure_key, procedure = read_trov_key(data, "trov:procedure")
        procedure_id = reference_id(procedure)
        if procedure_id is not None:
            known_keys.add(procedure_key)
        command_key, command = read_trov_key(data, "trov:command")
        if isinstance(command, str):
            known_keys.add(command_key)
        else:
            command = None
        # JSON-LD ignores a property whose value is null, so it is dropped.
        for term in ("trov:procedure", "trov:command"):
            known_keys.update(null_trov_keys(data, term))
        extra = {k: v for k, v in data.items() if k not in known_keys}

        return cls(
            performance_id=data["@id"],
            comment=data.get("rdfs:comment", ""),
            conducted_by_id=data.get("trov:wasConductedBy", {}).get("@id", "trs"),
            started_at=_parse_dt(data.get("trov:startedAtTime")),
            ended_at=_parse_dt(data.get("trov:endedAtTime")),
            accessed_arrangements=_parse_refs(data.get("trov:accessedArrangement")),
            contributed_to_arrangements=_parse_refs(
                data.get("trov:contributedToArrangement")
            ),
            attributes=attributes,
            procedure_id=procedure_id,
            command=command,
            extra_attributes=extra,
        )
