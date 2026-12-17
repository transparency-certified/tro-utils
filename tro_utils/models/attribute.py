"""TROAttribute model.

Represents a transparency claim about a TRO as a whole.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ._base import TROVModel
from .vocabulary import single_type


@dataclass
class TROAttribute(TROVModel):
    """A TRO-level attribute (e.g. ``trov:IdentifiesAllInputData``).

    A TRO attribute is warranted by a TRS capability, either directly or
    through :class:`~tro_utils.models.performance.PerformanceAttribute`
    instances.  See :class:`~tro_utils.TROAttributeType`.
    """

    attribute_id: str
    attribute_type: str
    # The @ids of the TRS capabilities and performance attributes that
    # warrant the claim; TROV requires at least one.
    warranted_by_ids: list[str]
    # Values of trov:warrantedBy in a loaded declaration that are not
    # references -- a bare string, say.  Kept so that save() reports them
    # rather than dropping them unseen.
    unreadable_warrants: list[Any] = field(default_factory=list)

    # ------------------------------------------------------------------
    # JSON-LD serialisation
    # ------------------------------------------------------------------

    def to_jsonld(self) -> dict[str, Any]:
        warrants = [{"@id": warrant} for warrant in self.warranted_by_ids]
        warrants += self.unreadable_warrants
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
                warrant is one reference or a list of them.  A missing one,
                or one that is not a reference, loads, and is reported when
                the TRO is saved.

        Returns:
            :class:`TROAttribute` instance.
        """
        warrants = data.get("trov:warrantedBy", [])
        if not isinstance(warrants, list):
            warrants = [warrants]

        def is_reference(value: Any) -> bool:
            return isinstance(value, dict) and isinstance(value.get("@id"), str)

        return cls(
            attribute_id=data["@id"],
            attribute_type=single_type(data, "TRO attribute", RuntimeError),
            warranted_by_ids=[ref["@id"] for ref in warrants if is_reference(ref)],
            unreadable_warrants=[w for w in warrants if not is_reference(w)],
        )
