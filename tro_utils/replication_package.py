"""ReplicationPackage — verifies a research package against a TRO arrangement.

Provides a standalone :class:`ReplicationPackage` class for verifying that a
directory or zip archive matches the file-hash mapping recorded in an
:class:`~tro_utils.models.arrangement.ArtifactArrangement`.
"""

from __future__ import annotations

import os
import pathlib
import zipfile
from dataclasses import dataclass, field
from typing import Iterator

from .models.artifact import ResearchArtifact
from .models.hash_value import HashValue
from .models.hashing import (
    DEFAULT_ALGORITHMS,
    SUPPORTED_ALGORITHMS,
    Hasher,
    is_keyed,
)


@dataclass
class VerificationResult:
    """Result of a :meth:`ReplicationPackage.verify` call."""

    files_missing_in_arrangement: list[str] = field(default_factory=list)
    mismatched_hashes: list[tuple[str, str | None, str]] = field(default_factory=list)
    files_missing_in_package: list[str] = field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        """``True`` when all checks pass."""
        return not (
            self.files_missing_in_arrangement
            or self.mismatched_hashes
            or self.files_missing_in_package
        )


class ReplicationPackage:
    """Verify a research package (directory or zip) against an arrangement.

    Example::

        from tro_utils.models import TransparentResearchObject
        from tro_utils.replication_package import ReplicationPackage

        tro = TransparentResearchObject.load("my_tro.jsonld")
        arrangement = tro.arrangements[1]           # "after execution" snapshot
        result = ReplicationPackage.verify(
            arrangement, tro.composition, "path/to/package"
        )
        if result.is_valid:
            print("Package matches arrangement.")
    """

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    @classmethod
    def verify(
        cls,
        arrangement,
        composition,
        package: str | pathlib.Path,
        subpath: str | None = None,
        hmac_key: bytes | None = None,
        key_id: str | None = None,
    ) -> VerificationResult:
        """Verify *package* against *arrangement*.

        Each file is checked against every hash of its artifact that can be
        recomputed: the unkeyed ones always, the ``hmac-sha256`` ones when
        *hmac_key* is given and *key_id* matches their ``trov:hashKeyId``.

        Args:
            arrangement: :class:`~tro_utils.models.arrangement.ArtifactArrangement`
                to compare against.
            composition: :class:`~tro_utils.models.composition.ArtifactComposition`
                that owns the artifact hashes.
            package: Path to a directory or ``.zip`` file to inspect.
            subpath: If set, only package entries whose path starts with
                *subpath* are considered (relative to *subpath* after stripping).
            hmac_key: Secret key for checking ``hmac-sha256`` hashes.
            key_id: The ``trov:hashKeyId`` naming *hmac_key*, if the hashes
                record one.

        Returns:
            A :class:`VerificationResult` describing any discrepancies.

        Raises:
            ValueError: If an artifact has only hashes that cannot be
                recomputed without the (right) HMAC key.
        """
        expected: dict[str, ResearchArtifact] = {}
        for location in arrangement.locations:
            artifact = composition.get_by_id(location.artifact_id)
            if artifact is not None:
                expected[location.path] = artifact
        hasher = cls._hasher_for(expected, hmac_key, key_id)
        result = VerificationResult()

        for rel_filename, file_hashes in cls._iterate_package_files(
            package, subpath, hasher
        ):
            artifact = expected.pop(rel_filename, None)
            if artifact is None:
                result.files_missing_in_arrangement.append(rel_filename)
                result.mismatched_hashes.append(
                    (rel_filename, None, file_hashes[0].to_string())
                )
                continue
            mismatch = cls._mismatch(artifact, file_hashes)
            if mismatch is not None:
                expected_hash, actual_hash = mismatch
                result.mismatched_hashes.append(
                    (rel_filename, expected_hash, actual_hash)
                )

        # Files present in the arrangement but absent from the package
        result.files_missing_in_package = sorted(expected.keys())
        result.files_missing_in_arrangement.sort()
        result.mismatched_hashes.sort()
        return result

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _hasher_for(
        expected: dict[str, ResearchArtifact],
        hmac_key: bytes | None,
        key_id: str | None,
    ) -> Hasher:
        """Return a hasher for every recomputable algorithm *expected* uses."""
        algorithms: dict[str, None] = {}
        for path, artifact in expected.items():
            usable = [
                h.algorithm
                for h in artifact.hashes
                if h.algorithm in SUPPORTED_ALGORITHMS
                and (
                    not is_keyed(h.algorithm)
                    or (hmac_key is not None and h.key_id == key_id)
                )
            ]
            keyed = [h for h in artifact.hashes if is_keyed(h.algorithm)]
            if not usable and keyed:
                names = ", ".join(sorted({repr(h.key_id) for h in keyed}))
                raise ValueError(
                    f"{path!r} has only keyed hashes; verifying it needs the "
                    f"HMAC key (key id {names})"
                )
            algorithms.update(dict.fromkeys(usable))
        return Hasher(
            algorithms=tuple(algorithms) or DEFAULT_ALGORITHMS,
            hmac_key=hmac_key,
            key_id=key_id,
        )

    @staticmethod
    def _mismatch(
        artifact: ResearchArtifact, file_hashes: list[HashValue]
    ) -> tuple[str, str] | None:
        """Return ``(expected, actual)`` hash strings if *file_hashes* disagree.

        The file agrees with *artifact* when every hash they share matches and
        they share at least one.
        """
        computed = {h.slot: h for h in file_hashes}
        shared = [h for h in artifact.hashes if h.slot in computed]
        for h in shared:
            if computed[h.slot].value != h.value:
                return h.to_string(), computed[h.slot].to_string()
        if not shared:
            return artifact.hash.to_string(), file_hashes[0].to_string()
        return None

    @staticmethod
    def _iterate_package_files(
        package: str | pathlib.Path,
        subpath: str | None,
        hasher: Hasher,
    ) -> Iterator[tuple[str, list[HashValue]]]:
        """Yield ``(relative_path, hashes)`` pairs from *package*.

        Args:
            package: Directory or zip archive path.
            subpath: Optional path prefix to strip (directories inside zip).
            hasher: Computes the hashes of each file.

        Yields:
            Tuples of ``(relative_filename, hashes)``.
        """
        package = pathlib.Path(package)
        if package.is_dir():
            yield from ReplicationPackage._iter_directory(package, subpath, hasher)
        else:
            yield from ReplicationPackage._iter_zip(package, subpath, hasher)

    @staticmethod
    def _iter_directory(
        root: pathlib.Path,
        subpath: str | None,
        hasher: Hasher,
    ) -> Iterator[tuple[str, list[HashValue]]]:
        # os.walk yields filesystem order, so sort to keep the reported
        # discrepancy lists identical from one machine to the next.
        discovered: list[pathlib.Path] = []
        for dirpath, _dirs, files in os.walk(root):
            for filename in files:
                discovered.append(pathlib.Path(dirpath) / filename)
        discovered.sort(key=lambda p: p.relative_to(root).as_posix())

        for filepath in discovered:
            original = filepath.relative_to(root).as_posix()
            rel = ReplicationPackage._apply_subpath(original, subpath)
            if rel is None:
                continue
            yield rel, hasher.hash_file(filepath)

    @staticmethod
    def _iter_zip(
        zip_path: pathlib.Path,
        subpath: str | None,
        hasher: Hasher,
    ) -> Iterator[tuple[str, list[HashValue]]]:
        with zipfile.ZipFile(zip_path, "r") as zf:
            for fileinfo in zf.infolist():
                rel = ReplicationPackage._apply_subpath(fileinfo.filename, subpath)
                if rel is None:
                    continue
                with zf.open(fileinfo.filename) as f:
                    yield rel, hasher.hash_fileobj(f)

    @staticmethod
    def _apply_subpath(original: str, subpath: str | None) -> str | None:
        """Strip *subpath* prefix from *original*, or return ``None`` to skip."""
        if subpath is None:
            return original
        import pathlib as _pl

        orig = _pl.PurePosixPath(original)
        sub = _pl.PurePosixPath(subpath)
        try:
            return orig.relative_to(sub).as_posix()
        except ValueError:
            return None
