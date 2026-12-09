"""ArtifactArrangement and ArtifactLocation models.

An arrangement is a snapshot of file locations at a particular point in time,
linking each file path to a :class:`~tro_utils.models.artifact.ResearchArtifact`
stored in the :class:`~tro_utils.models.composition.ArtifactComposition`.
"""

from __future__ import annotations

import json
import os
import pathlib
from dataclasses import dataclass, field
from typing import Any

from ._base import TROVModel, natural_id_key
from .artifact import ResearchArtifact
from .composition import ArtifactComposition
from .hash_value import HashValue
from .hashing import Hasher


@dataclass
class ArtifactLocation(TROVModel):
    """A single (path, artifact) binding within an arrangement."""

    location_id: str
    artifact_id: str
    path: str

    def to_jsonld(self) -> dict[str, Any]:
        return {
            "@id": self.location_id,
            "@type": "trov:ArtifactLocation",
            "trov:artifact": {"@id": self.artifact_id},
            "trov:path": self.path,
        }

    @classmethod
    def from_jsonld(cls, data: dict[str, Any]) -> "ArtifactLocation":
        return cls(
            location_id=data["@id"],
            artifact_id=data["trov:artifact"]["@id"],
            path=data["trov:path"],
        )


@dataclass
class ArtifactArrangement(TROVModel):
    """A snapshot of all artifact locations at a given point in time."""

    arrangement_id: str
    comment: str = ""
    locations: list[ArtifactLocation] = field(default_factory=list)

    # ------------------------------------------------------------------
    # Convenience constructors
    # ------------------------------------------------------------------

    @classmethod
    def from_directory(
        cls,
        directory: str | pathlib.Path,
        composition: ArtifactComposition,
        arrangement_id: str,
        comment: str | None = None,
        ignore_dirs: list[str] | None = None,
        resolve_symlinks: bool = True,
        hasher: Hasher | None = None,
    ) -> "ArtifactArrangement":
        """Scan *directory* and create an arrangement, updating *composition* in place.

        New files are added to *composition*; existing files (by hash) are
        reused, and gain any hash *hasher* computes that they do not have yet.

        Args:
            directory: Root directory to scan.
            composition: The :class:`ArtifactComposition` to add new artifacts to.
            arrangement_id: The ``@id`` for this arrangement (e.g. ``"arrangement/1"``).
            comment: Human-readable description of this arrangement snapshot.
            ignore_dirs: Directory names to skip (default: ``[".git"]``).
            resolve_symlinks: Whether to follow symlinks when walking the tree.
            hasher: Decides which hashes to compute for each file (default:
                sha256 only).

        Returns:
            A new :class:`ArtifactArrangement`.

        Raises:
            ValueError: If *hasher* shares no algorithm with some artifact
                already in *composition* (see
                :meth:`ArtifactComposition.require_comparable`).
            HashConflictError: If a file agrees with an existing artifact on
                some algorithms and not others, e.g. under a different HMAC key.
        """
        import magic  # local import

        if ignore_dirs is None:
            ignore_dirs = [".git"]
        if comment is None:
            comment = f"Scanned {directory}"

        directory = pathlib.Path(directory)
        magic_wrapper = magic.Magic(mime=True, uncompress=False)

        # Collect the file list first, then sort by relative path.  os.walk
        # yields entries in filesystem order, which differs between machines;
        # since this order decides both artifact @id assignment below and the
        # order of trov:hasArtifactLocation, scanning the same tree twice has
        # to walk it in the same order to produce the same declaration.
        discovered: list[pathlib.Path] = []
        for root, dirs, files in os.walk(str(directory)):
            dirs[:] = [d for d in dirs if d not in ignore_dirs]
            for filename in files:
                discovered.append(pathlib.Path(root) / filename)
        discovered.sort(key=lambda p: p.relative_to(directory).as_posix())

        if hasher is None:
            hasher = Hasher()
        composition.require_comparable({hasher.slot(a) for a in hasher.algorithms})

        # Hash all files in the directory
        file_hashes: dict[pathlib.Path, list[HashValue]] = {
            filepath: cls._hashes_for_file(filepath, hasher, resolve_symlinks)
            for filepath in discovered
        }

        # Match every file before changing the composition, so that a file
        # that cannot be added (HashConflictError) leaves it untouched.
        file_artifacts: dict[pathlib.Path, ResearchArtifact] = {}
        new_artifacts: dict[frozenset[HashValue], ResearchArtifact] = {}
        new_hashes: list[tuple[ResearchArtifact, list[HashValue]]] = []
        for filepath, hashes in file_hashes.items():
            artifact = composition.find_matching(hashes)
            if artifact is not None:
                new_hashes.append((artifact, hashes))
            elif frozenset(hashes) in new_artifacts:
                # Same content as a file found earlier in this scan
                artifact = new_artifacts[frozenset(hashes)]
            else:
                if filepath.is_symlink():
                    mime_type = "inode/symlink"
                else:
                    mime_type = (
                        magic_wrapper.from_file(str(filepath))
                        or "application/octet-stream"
                    )
                artifact = ResearchArtifact(
                    artifact_id=composition.next_artifact_id(len(new_artifacts)),
                    hash=hashes,
                    mime_type=mime_type,
                )
                new_artifacts[frozenset(hashes)] = artifact
            file_artifacts[filepath] = artifact
        composition.update(list(new_artifacts.values()), new_hashes)

        # Build locations
        locations: list[ArtifactLocation] = []
        for i, (filepath, artifact) in enumerate(file_artifacts.items()):
            rel_path = filepath.relative_to(directory).as_posix()
            locations.append(
                ArtifactLocation(
                    location_id=f"{arrangement_id}/location/{i}",
                    artifact_id=artifact.artifact_id,
                    path=rel_path,
                )
            )

        return cls(
            arrangement_id=arrangement_id,
            comment=comment,
            locations=locations,
        )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _hashes_for_file(
        filepath: pathlib.Path, hasher: Hasher, resolve_symlinks: bool = True
    ) -> list[HashValue]:
        """Return *hasher*'s hashes of *filepath*, or ``none:`` for symlinks/non-files."""
        if not filepath.is_file() or filepath.is_symlink():
            return [HashValue(algorithm="none", value="")]
        return hasher.hash_file(filepath)

    @staticmethod
    def _sha256_for_file(filepath: str, resolve_symlinks: bool = True) -> str:
        """Return ``"sha256:<hex>"`` for *filepath*, or ``"none:"`` for symlinks/non-files."""
        hashes = ArtifactArrangement._hashes_for_file(
            pathlib.Path(filepath), Hasher(), resolve_symlinks
        )
        return hashes[0].to_string()

    def to_path_hash_map(
        self, composition: ArtifactComposition
    ) -> dict[str, str | None]:
        """Return a ``{relative_path: "<algorithm>:<hex>"}`` binding.

        Each path maps to its artifact's main unkeyed hash (see
        :attr:`ResearchArtifact.unkeyed_hash`), normally its sha256, so the
        values compare with :meth:`TRO.sha256_for_file`.  A path whose
        artifact has only keyed hashes maps to ``None``: those cannot be
        recomputed without the key.

        Requires the corresponding :class:`ArtifactComposition` to resolve
        artifact IDs to hash strings.

        Args:
            composition: The composition that owns the artifacts referenced here.

        Returns:
            Dict mapping relative file path to hash string.
        """
        result: dict[str, str | None] = {}
        for location in self.locations:
            artifact = composition.get_by_id(location.artifact_id)
            if artifact is not None:
                h = artifact.unkeyed_hash
                result[location.path] = h.to_string() if h is not None else None
        return result

    # ------------------------------------------------------------------
    # JSON-LD serialisation
    # ------------------------------------------------------------------

    def to_jsonld(self) -> dict[str, Any]:
        return {
            "@id": self.arrangement_id,
            "@type": "trov:ArtifactArrangement",
            "rdfs:comment": self.comment,
            "trov:hasArtifactLocation": [
                loc.to_jsonld() for loc in self._sorted_locations()
            ],
        }

    def _sorted_locations(self) -> list[ArtifactLocation]:
        """Return locations in a stable, machine-independent order.

        Sorted by path so a declaration serialises identically wherever it was
        produced; ``location_id`` breaks ties for the rare duplicate path.
        """
        return sorted(
            self.locations, key=lambda loc: (loc.path, natural_id_key(loc.location_id))
        )

    @classmethod
    def from_jsonld(cls, data: dict[str, Any]) -> "ArtifactArrangement":
        """Deserialise from a JSON-LD arrangement dict.

        Args:
            data: Dict with ``@id``, ``rdfs:comment``, ``trov:hasArtifactLocation``.

        Returns:
            :class:`ArtifactArrangement` instance.
        """
        locations = [
            ArtifactLocation.from_jsonld(loc)
            for loc in data.get("trov:hasArtifactLocation", [])
        ]
        return cls(
            arrangement_id=data["@id"],
            comment=data.get("rdfs:comment", ""),
            locations=locations,
        )

    # ------------------------------------------------------------------
    # Snapshot serialisation / deserialisation
    # ------------------------------------------------------------------

    def to_snapshot(self, composition: ArtifactComposition) -> dict[str, Any]:
        """Serialise this arrangement and its referenced artifacts as a standalone dict.

        The returned structure is self-contained: it embeds the subset of
        *composition* artifacts that are referenced by this arrangement so the
        snapshot can be loaded into a different TRO without the original
        composition.

        Args:
            composition: The composition that owns the artifacts referenced by
                this arrangement.

        Returns:
            A JSON-serialisable dict.
        """
        artifact_ids = {loc.artifact_id for loc in self.locations}
        artifacts = sorted(
            (
                a.to_jsonld()
                for a in composition.artifacts
                if a.artifact_id in artifact_ids
            ),
            key=lambda a: natural_id_key(a["@id"]),
        )
        return {
            "@type": "trov:ArrangementSnapshot",
            "rdfs:comment": self.comment,
            "trov:hasArtifactLocation": [
                loc.to_jsonld() for loc in self._sorted_locations()
            ],
            "trov:hasArtifact": artifacts,
        }

    def save_snapshot(
        self, filepath: str | pathlib.Path, composition: ArtifactComposition
    ) -> None:
        """Write this arrangement as a standalone snapshot JSON-LD file.

        Args:
            filepath: Destination path (will be created/overwritten).
            composition: The composition that owns the referenced artifacts.
        """
        with open(filepath, "w") as f:
            json.dump(self.to_snapshot(composition), f, indent=2, sort_keys=True)

    @classmethod
    def from_snapshot(
        cls,
        data: dict[str, Any],
        target_composition: ArtifactComposition,
        arrangement_id: str,
        comment: str | None = None,
    ) -> "ArtifactArrangement":
        """Merge snapshot data into *target_composition* and return a new arrangement.

        Artifacts are matched by content hash so duplicates are never inserted;
        a matched artifact gains the snapshot's hashes it lacks.  Location IDs are rewritten to fit the new *arrangement_id*.

        Args:
            data: Dict previously produced by :meth:`to_snapshot`.
            target_composition: The composition to merge artifacts into.
            arrangement_id: The ``@id`` to assign to the new arrangement.
            comment: Override the comment stored in *data* when provided.

        Returns:
            A new :class:`ArtifactArrangement` whose locations point to
            artifacts in *target_composition*.

        Raises:
            ValueError: If the snapshot cannot be compared with
                *target_composition*, or a location refers to an artifact the
                snapshot does not contain.  *target_composition* is left
                unchanged.
            HashConflictError: As for :meth:`from_directory`.
        """
        from .artifact import ResearchArtifact

        # Build a local lookup: snapshot-local artifact @id to ResearchArtifact
        snap_artifacts: dict[str, ResearchArtifact] = {
            art_data["@id"]: ResearchArtifact.from_jsonld(art_data)
            for art_data in data.get("trov:hasArtifact", [])
        }

        # The snapshot was hashed in one pass, so its files share their
        # algorithms; symlinks, hashed as "none", are left out.
        snap_slots = [
            {h.slot for h in a.hashes}
            for a in snap_artifacts.values()
            if {h.slot for h in a.hashes} != {("none", None)}
        ]
        if snap_slots:
            target_composition.require_comparable(set.intersection(*snap_slots))

        # Merge each snapshot artifact into the target composition, tracking
        # IDs.  Iterate in a fixed order: this decides the @id each artifact
        # gets in the target composition.
        # Everything is matched before the composition changes, as in
        # from_directory().
        id_remap: dict[str, str] = {}  # snapshot_id to target composition id
        new_artifacts: dict[frozenset[HashValue], ResearchArtifact] = {}
        new_hashes: list[tuple[ResearchArtifact, list[HashValue]]] = []
        for snap_id in sorted(snap_artifacts, key=natural_id_key):
            artifact = snap_artifacts[snap_id]
            existing = target_composition.find_matching(artifact.hashes)
            if existing is not None:
                new_hashes.append((existing, artifact.hashes))
            else:
                key = frozenset(artifact.hashes)
                existing = new_artifacts.get(key)
                if existing is None:
                    existing = new_artifacts[key] = ResearchArtifact(
                        artifact_id=target_composition.next_artifact_id(
                            len(new_artifacts)
                        ),
                        hash=list(artifact.hashes),
                        mime_type=artifact.mime_type,
                    )
            id_remap[snap_id] = existing.artifact_id

        # Rebuild locations with remapped artifact IDs, in path order so the
        # new location @ids do not depend on the snapshot's internal ordering.
        locations: list[ArtifactLocation] = []
        raw_locations = sorted(
            data.get("trov:hasArtifactLocation", []),
            key=lambda loc: (loc["trov:path"], natural_id_key(loc["@id"])),
        )
        for i, loc_data in enumerate(raw_locations):
            snap_art_id = loc_data["trov:artifact"]["@id"]
            if snap_art_id not in id_remap:
                raise ValueError(
                    f"Snapshot location {loc_data['@id']!r} refers to "
                    f"{snap_art_id!r}, which is not among its artifacts"
                )
            locations.append(
                ArtifactLocation(
                    location_id=f"{arrangement_id}/location/{i}",
                    artifact_id=id_remap[snap_art_id],
                    path=loc_data["trov:path"],
                )
            )

        # Only now, with the whole snapshot accepted, change the composition.
        target_composition.update(list(new_artifacts.values()), new_hashes)

        return cls(
            arrangement_id=arrangement_id,
            comment=comment if comment is not None else data.get("rdfs:comment", ""),
            locations=locations,
        )

    @classmethod
    def load_snapshot(
        cls,
        filepath: str | pathlib.Path,
        target_composition: ArtifactComposition,
        arrangement_id: str,
        comment: str | None = None,
    ) -> "ArtifactArrangement":
        """Load a snapshot file and merge it into *target_composition*.

        Args:
            filepath: Path to a JSON-LD snapshot file previously saved with
                :meth:`save_snapshot`.
            target_composition: The composition to merge artifacts into.
            arrangement_id: The ``@id`` to assign to the new arrangement.
            comment: Override the comment stored in the file when provided.

        Returns:
            A new :class:`ArtifactArrangement`.
        """
        with open(filepath) as f:
            data = json.load(f)
        return cls.from_snapshot(data, target_composition, arrangement_id, comment)
