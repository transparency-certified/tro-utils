"""TrustedResearchPerformance and PerformanceAttribute models."""

from __future__ import annotations

import datetime
from dataclasses import dataclass, field
from typing import Any

from .vocabulary import compact_trov, single_type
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

    Warranted by a :class:`~tro_utils.models.trs.TRSCapability`.
    """

    attribute_id: str
    attribute_type: str
    warranted_by_id: str

    # ------------------------------------------------------------------
    # JSON-LD serialisation
    # ------------------------------------------------------------------

    def to_jsonld(self) -> dict[str, Any]:
        return {
            "@id": self.attribute_id,
            "@type": self.attribute_type,
            "trov:warrantedBy": {"@id": self.warranted_by_id},
        }

    @classmethod
    def from_jsonld(cls, data: dict[str, Any]) -> "PerformanceAttribute":
        return cls(
            attribute_id=data["@id"],
            attribute_type=single_type(data, "performance attribute", RuntimeError),
            warranted_by_id=data["trov:warrantedBy"]["@id"],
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
        ``trov:`` names or in full.  One that is not one reference, or not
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
            if value is None:
                return []
            if isinstance(value, list):
                return [ArrangementBinding.from_jsonld(item) for item in value]
            return [ArrangementBinding.from_jsonld(value)]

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

        def _single(term: str) -> tuple[str | None, Any]:
            """Return the one key naming *term*, however it is written, and
            its value; ``(None, None)`` if there is none, or several."""
            keys = [k for k in data if compact_trov(k) == term]
            return (keys[0], data[keys[0]]) if len(keys) == 1 else (None, None)

        procedure_key, procedure = _single("trov:procedure")
        procedure_id = None
        if isinstance(procedure, dict) and set(procedure) == {"@id"}:
            if isinstance(procedure["@id"], str):
                procedure_id = procedure["@id"]
                known_keys.add(procedure_key)
        command_key, command = _single("trov:command")
        if isinstance(command, str):
            known_keys.add(command_key)
        else:
            command = None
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
