"""ArtifactComposition and CompositionFingerprint models."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any

from ._base import TROVModel, natural_id_key
from .artifact import ResearchArtifact
from .hash_value import HashValue, describe_slot


@dataclass(frozen=True)
class CompositionFingerprint(TROVModel):
    """SHA-256 fingerprint over the sorted artifact hashes in a composition."""

    hash: HashValue

    @classmethod
    def compute(cls, artifacts: list[ResearchArtifact]) -> "CompositionFingerprint":
        """Compute the fingerprint for a list of artifacts.

        The fingerprint is sha256 of the sorted, concatenated artifact hash
        values.  Every hash of every artifact counts, so an artifact hashed
        with several algorithms contributes several values.

        Args:
            artifacts: List of :class:`ResearchArtifact` to fingerprint.

        Returns:
            A new :class:`CompositionFingerprint`.
        """
        hash_values = sorted(h.value for a in artifacts for h in a.hashes)
        digest = hashlib.sha256("".join(hash_values).encode("utf-8")).hexdigest()
        return cls(hash=HashValue(algorithm="sha256", value=digest))

    # ------------------------------------------------------------------
    # JSON-LD serialisation
    # ------------------------------------------------------------------

    def to_jsonld(self) -> dict[str, Any]:
        return {
            "@id": "fingerprint",
            "@type": "trov:CompositionFingerprint",
            "trov:hash": self.hash.to_jsonld(),
        }

    @classmethod
    def from_jsonld(cls, data: dict[str, Any]) -> "CompositionFingerprint":
        return cls(hash=HashValue.from_jsonld(data["trov:hash"]))


@dataclass
class ArtifactComposition(TROVModel):
    """Registry of all unique :class:`ResearchArtifact` objects in a TRO."""

    composition_id: str = "composition/1"
    artifacts: list[ResearchArtifact] = field(default_factory=list)
    fingerprint: CompositionFingerprint | None = None
    # (slot, value) -> first artifact with that hash; see _hash_index()
    _index: dict | None = field(default=None, init=False, repr=False, compare=False)

    # ------------------------------------------------------------------
    # Mutation
    # ------------------------------------------------------------------

    # Artifacts and their hashes should only be changed through these
    # methods, which keep the fingerprint and the hash index in step.

    def add_artifact(self, artifact: ResearchArtifact) -> None:
        """Append *artifact* and recompute the fingerprint.

        Args:
            artifact: The artifact to add.
        """
        self.update(new_artifacts=[artifact])

    def add_hashes(self, artifact: ResearchArtifact, hashes: list[HashValue]) -> None:
        """Record new *hashes* on *artifact*, recomputing the fingerprint if any.

        Args:
            artifact: An artifact of this composition.
            hashes: Hashes of the artifact's content; those with an
                ``(algorithm, key_id)`` the artifact already has are ignored.
        """
        self.update(new_hashes=[(artifact, hashes)])

    def update(
        self,
        new_artifacts: list[ResearchArtifact] = (),
        new_hashes: list[tuple[ResearchArtifact, list[HashValue]]] = (),
    ) -> None:
        """Add artifacts and hashes, then recompute the fingerprint once.

        Args:
            new_artifacts: Artifacts to append.
            new_hashes: ``(artifact, hashes)`` pairs as for :meth:`add_hashes`.
        """
        index = self._hash_index()
        changed = False
        for artifact in new_artifacts:
            self.artifacts.append(artifact)
            self._index_hashes(index, artifact, artifact.hashes)
            changed = True
        for artifact, hashes in new_hashes:
            added = artifact._merge_hashes(hashes)
            self._index_hashes(index, artifact, added)
            changed = changed or bool(added)
        if changed:
            self._recompute_fingerprint()

    def require_comparable(self, slots: set[tuple[str, str | None]]) -> None:
        """Refuse new hashes that could not be compared with every artifact.

        A file is recognised as an existing artifact only through an
        ``(algorithm, key_id)`` both have.  Content hashed with *slots* that
        share none with some artifact would become a second artifact for the
        same bytes, so this is refused up front.

        Args:
            slots: The ``(algorithm, key_id)`` pairs about to be computed.

        Raises:
            ValueError: If some artifact shares none of *slots*.
        """
        for artifact in self.artifacts:
            own = {h.slot for h in artifact.hashes}
            if own <= {("none", None)}:  # symlinks and other non-files
                continue
            if not own & slots:
                names = ", ".join(describe_slot(*s) for s in sorted(own, key=str))
                raise ValueError(
                    f"{artifact.artifact_id} was hashed only with {names}; "
                    "include at least one of these algorithms (with the same "
                    "key id) so the same file is not recorded twice"
                )

    def _recompute_fingerprint(self) -> None:
        self.fingerprint = CompositionFingerprint.compute(self.artifacts)

    # ------------------------------------------------------------------
    # Lookup helpers
    # ------------------------------------------------------------------

    def get_by_hash(self, hash_str: str) -> ResearchArtifact | None:
        """Return the artifact whose hash string matches *hash_str*, or ``None``.

        Args:
            hash_str: Hash string in ``"<algorithm>:<value>"`` form.
        """
        for artifact in self.artifacts:
            if any(h.to_string() == hash_str for h in artifact.hashes):
                return artifact
        return None

    def find_matching(self, hashes: list[HashValue]) -> ResearchArtifact | None:
        """Return the artifact whose content *hashes* describe, or ``None``.

        See :meth:`ResearchArtifact.matches`.  Artifacts that share no
        ``(algorithm, key_id)`` with *hashes* cannot match; see
        :meth:`require_comparable`.

        Args:
            hashes: Hashes of some content.

        Raises:
            HashConflictError: If an artifact agrees with *hashes* on some
                algorithms and disagrees on others.
        """
        index = self._hash_index()
        candidates: list[ResearchArtifact] = []
        for h in hashes:
            artifact = index.get((h.slot, h.value))
            if artifact is not None and all(artifact is not c for c in candidates):
                candidates.append(artifact)
        for artifact in candidates:
            if artifact.matches(hashes):
                return artifact
        return None

    def _hash_index(self) -> dict:
        """Map every ``(slot, value)`` to the first artifact holding it.

        Built on first use and kept up to date by :meth:`update`.
        """
        if self._index is None:
            self._index = {}
            for artifact in self.artifacts:
                self._index_hashes(self._index, artifact, artifact.hashes)
        return self._index

    @staticmethod
    def _index_hashes(
        index: dict, artifact: ResearchArtifact, hashes: list[HashValue]
    ) -> None:
        for h in hashes:
            index.setdefault((h.slot, h.value), artifact)

    def get_by_id(self, artifact_id: str) -> ResearchArtifact | None:
        """Return the artifact with the given ``@id``, or ``None``."""
        for artifact in self.artifacts:
            if artifact.artifact_id == artifact_id:
                return artifact
        return None

    def next_artifact_id(self, offset: int = 0) -> str:
        """Return the next sequential artifact ``@id``.

        Args:
            offset: How many artifacts about to be added come before this one.
        """
        return f"{self.composition_id}/artifact/{len(self.artifacts) + offset}"

    # ------------------------------------------------------------------
    # JSON-LD serialisation
    # ------------------------------------------------------------------

    def to_jsonld(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "@id": self.composition_id,
            "@type": "trov:ArtifactComposition",
            "trov:hasArtifact": sorted(
                [a.to_jsonld() for a in self.artifacts],
                key=lambda x: natural_id_key(x["@id"]),
            ),
        }
        if self.fingerprint:
            result["trov:hasFingerprint"] = self.fingerprint.to_jsonld()
        return result

    @classmethod
    def from_jsonld(cls, data: dict[str, Any]) -> "ArtifactComposition":
        """Deserialise from a JSON-LD composition dict.

        Args:
            data: Dict with ``@id``, ``trov:hasArtifact`` list, and optional fingerprint.

        Returns:
            :class:`ArtifactComposition` instance.
        """
        artifacts = [
            ResearchArtifact.from_jsonld(a) for a in data.get("trov:hasArtifact", [])
        ]
        fingerprint = None
        if "trov:hasFingerprint" in data:
            fingerprint = CompositionFingerprint.from_jsonld(
                data["trov:hasFingerprint"]
            )

        obj = cls(
            composition_id=data.get("@id", "composition/1"),
            artifacts=artifacts,
            fingerprint=fingerprint,
        )
        return obj
