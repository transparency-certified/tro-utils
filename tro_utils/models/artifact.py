"""ResearchArtifact model.

Represents a single research artifact (file) tracked within a TRO
composition, including its content hash and MIME type.
"""

from __future__ import annotations

import pathlib
from dataclasses import dataclass
from typing import Any

from ._base import TROVModel
from .hash_value import HashValue
from .hashing import Hasher, is_keyed


def _main_hash_order(h: HashValue) -> tuple:
    return (is_keyed(h.algorithm), h.algorithm != "sha256", h.algorithm, h.key_id or "")


class HashConflictError(ValueError):
    """Two sets of hashes agree on some algorithms and disagree on others.

    For the same content this practically only happens when a keyed hash was
    computed with a different secret key under the same ``trov:hashKeyId``.
    """


@dataclass(init=False)
class ResearchArtifact(TROVModel):
    """A single research artifact stored in an :class:`ArtifactComposition`.

    An artifact carries one hash per algorithm it was hashed with, e.g. an
    ``hmac-sha256`` and a ``sha256`` when an arrangement asked for both.
    """

    artifact_id: str
    hashes: list[HashValue]
    mime_type: str

    def __init__(
        self,
        artifact_id: str,
        hash: HashValue | list[HashValue],
        mime_type: str,
    ) -> None:
        self.artifact_id = artifact_id
        self.hashes = [hash] if isinstance(hash, HashValue) else list(hash)
        if not self.hashes:
            raise ValueError(f"Artifact {artifact_id!r} needs at least one hash")
        self.mime_type = mime_type

    @property
    def hash(self) -> HashValue:
        """The artifact's main hash.

        Unkeyed hashes come before keyed ones and sha256 before other
        algorithms; the rest are ordered by name.  The order the hashes were
        added in plays no part, so the choice survives a save and reload.
        """
        return min(self.hashes, key=_main_hash_order)

    @property
    def unkeyed_hash(self) -> HashValue | None:
        """The main hash among the unkeyed ones, or ``None`` if all are keyed."""
        unkeyed = [h for h in self.hashes if not is_keyed(h.algorithm)]
        return min(unkeyed, key=_main_hash_order) if unkeyed else None

    # ------------------------------------------------------------------
    # Matching
    # ------------------------------------------------------------------

    def matches(self, hashes: list[HashValue]) -> bool:
        """Return whether *hashes* describe this artifact's content.

        They do when they share at least one ``(algorithm, key_id)`` with this
        artifact and agree on every one they share.

        Raises:
            HashConflictError: If they agree on some shared algorithms and
                disagree on others.
        """
        disagreeing = self.disagreeing(hashes)
        shared = self.shared_slots(hashes)
        if disagreeing and len(disagreeing) < len(shared):
            expected, actual = disagreeing[0]
            raise HashConflictError(
                f"{self.artifact_id}: {expected.label} differs while the other "
                "hashes agree, so it was probably computed with a different key"
            )
        return bool(shared) and not disagreeing

    def shared_slots(self, hashes: list[HashValue]) -> set[tuple[str, str | None]]:
        """The ``(algorithm, key_id)`` pairs both this artifact and *hashes* have."""
        return {h.slot for h in self.hashes} & {h.slot for h in hashes}

    def disagreeing(self, hashes: list[HashValue]) -> list[tuple[HashValue, HashValue]]:
        """Return ``(own, other)`` pairs for each shared slot whose values differ."""
        own = {h.slot: h for h in self.hashes}
        return [
            (own[h.slot], h)
            for h in hashes
            if h.slot in own and own[h.slot].value != h.value
        ]

    def _merge_hashes(self, hashes: list[HashValue]) -> list[HashValue]:
        """Record those of *hashes* whose ``(algorithm, key_id)`` is new here.

        Called by :meth:`ArtifactComposition.add_hashes`, which also keeps its
        fingerprint and hash index in step; use that instead.

        Returns:
            The hashes that were added.
        """
        own = {h.slot for h in self.hashes}
        added = []
        for h in hashes:
            if h.slot not in own:
                self.hashes.append(h)
                own.add(h.slot)
                added.append(h)
        return added

    # ------------------------------------------------------------------
    # Convenience constructors
    # ------------------------------------------------------------------

    @classmethod
    def from_file(
        cls,
        path: str | pathlib.Path,
        artifact_id: str,
        hasher: Hasher | None = None,
    ) -> "ResearchArtifact":
        """Create a ``ResearchArtifact`` by hashing a file on disk.

        Args:
            path: Absolute or relative path to the file.
            artifact_id: The ``@id`` to assign (e.g. ``"composition/1/artifact/3"``).
            hasher: Decides which hashes to compute (default: sha256 only).

        Returns:
            A new :class:`ResearchArtifact`.

        Raises:
            FileNotFoundError: If *path* does not point to an existing regular file.
        """
        import magic  # local import — optional dep

        p = pathlib.Path(path)
        if not p.is_file():
            raise FileNotFoundError(f"Not a regular file: {p}")

        hashes = (hasher or Hasher()).hash_file(p)

        if p.is_symlink():
            mime_type = "inode/symlink"
        else:
            magic_wrapper = magic.Magic(mime=True, uncompress=False)
            mime_type = magic_wrapper.from_file(str(p)) or "application/octet-stream"

        return cls(artifact_id=artifact_id, hash=hashes, mime_type=mime_type)

    # ------------------------------------------------------------------
    # JSON-LD serialisation
    # ------------------------------------------------------------------

    def to_jsonld(self) -> dict[str, Any]:
        return {
            "@id": self.artifact_id,
            "@type": "trov:ResearchArtifact",
            "trov:hash": self._hashes_jsonld(),
            "trov:mimeType": self.mime_type,
        }

    def _hashes_jsonld(self) -> dict[str, Any] | list[dict[str, Any]]:
        """A single hash as an object, several as a list in a fixed order."""
        if len(self.hashes) == 1:
            return self.hashes[0].to_jsonld()
        return [
            h.to_jsonld()
            for h in sorted(self.hashes, key=lambda h: (h.algorithm, h.key_id or ""))
        ]

    @classmethod
    def from_jsonld(cls, data: dict[str, Any]) -> "ResearchArtifact":
        """Deserialise from a JSON-LD artifact dict.

        Args:
            data: Dict with ``@id``, ``trov:hash``/``trov:sha256``, ``trov:mimeType``.

        Returns:
            :class:`ResearchArtifact` instance.
        """
        # Support both new trov:hash and legacy trov:sha256
        if "trov:hash" in data:
            hashes = HashValue.all_from_jsonld(data["trov:hash"])
        elif "trov:sha256" in data:
            hashes = [HashValue(algorithm="sha256", value=data["trov:sha256"])]
        else:
            raise ValueError(f"Artifact has no recognisable hash field: {data!r}")

        return cls(
            artifact_id=data["@id"],
            hash=hashes,
            mime_type=data.get("trov:mimeType", "application/octet-stream"),
        )
