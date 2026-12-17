"""TROAttribute model.

Represents a transparency claim about a TRO as a whole.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ._base import TROVModel


@dataclass
class TROAttribute(TROVModel):
    """A TRO-level attribute (e.g. ``trov:IdentifiesAllInputData``).

    A TRO attribute is warranted by a TRS capability, either directly or
    through :class:`~tro_utils.models.performance.PerformanceAttribute`
    instances.  See :class:`~tro_utils.TROAttributeType`.
    """

    attribute_id: str
    # One type or several, as written.
    attribute_type: str | list[str]
    # The @ids of the TRS capabilities and performance attributes that
    # warrant the claim; TROV requires at least one.
    warranted_by_ids: list[str]

    # ------------------------------------------------------------------
    # JSON-LD serialisation
    # ------------------------------------------------------------------

    def to_jsonld(self) -> dict[str, Any]:
        warrants = [{"@id": warrant} for warrant in self.warranted_by_ids]
        return {
            "@id": self.attribute_id,
            "@type": self.attribute_type,
            "trov:warrantedBy": warrants[0] if len(warrants) == 1 else warrants,
        }

    @classmethod
    def from_jsonld(cls, data: dict[str, Any]) -> "TROAttribute":
        """Deserialise from a JSON-LD TRO attribute dict.

        Args:
            data: Dict with ``@id``, ``@type``, ``trov:warrantedBy``.  The
                warrant is one reference or a list of them.

        Returns:
            :class:`TROAttribute` instance.
        """
        warrants = data["trov:warrantedBy"]
        if not isinstance(warrants, list):
            warrants = [warrants]
        return cls(
            attribute_id=data["@id"],
            attribute_type=data["@type"],
            warranted_by_ids=[ref["@id"] for ref in warrants],
        )
