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
from typing import BinaryIO, Callable, ContextManager, Iterator

from .models.artifact import HashConflictError, ResearchArtifact
from .models.hash_value import HashValue
from .models.hashing import SUPPORTED_ALGORITHMS, Hasher, is_keyed

#: Opens one package file for binary reading.
_Opener = Callable[[], ContextManager[BinaryIO]]


@dataclass
class VerificationResult:
    """Result of a :meth:`ReplicationPackage.verify` call."""

    files_missing_in_arrangement: list[str] = field(default_factory=list)
    mismatched_hashes: list[tuple[str, str, str]] = field(default_factory=list)
    files_missing_in_package: list[str] = field(default_factory=list)
    #: ``(path, reason)`` for files none of whose hashes could be recomputed:
    #: keyed hashes checked without the (right) HMAC key, algorithms
    #: tro-utils does not implement, or symlinks recorded without a hash.
    files_unverifiable: list[tuple[str, str]] = field(default_factory=list)
    #: Files whose unkeyed hashes matched but whose keyed hashes did not: the
    #: content is as recorded, but the HMAC key given is not the one used.
    #: These do not make the package invalid.
    files_wrong_key: list[str] = field(default_factory=list)
    #: The paths among :attr:`files_unverifiable` that the (right) HMAC key
    #: would make checkable.
    files_needing_key: list[str] = field(default_factory=list)

    @property
    def blocked_by_key(self) -> bool:
        """``True`` when the HMAC key is all that kept the package from matching."""
        return bool(self.files_needing_key) and not (
            self.files_missing_in_arrangement
            or self.mismatched_hashes
            or self.files_missing_in_package
            or len(self.files_needing_key) < len(self.files_unverifiable)
        )

    @property
    def is_valid(self) -> bool:
        """``True`` when all checks pass."""
        return not (
            self.files_missing_in_arrangement
            or self.mismatched_hashes
            or self.files_missing_in_package
            or self.files_unverifiable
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
        A file with no recomputable hash is listed in
        :attr:`VerificationResult.files_unverifiable` rather than as a
        mismatch; the others are still checked.  Files not in the arrangement
        are listed only in
        :attr:`VerificationResult.files_missing_in_arrangement`.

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
            ValueError: If *hmac_key* is empty.
        """
        if hmac_key is not None and not hmac_key:
            raise ValueError("The HMAC key must not be empty")
        expected: dict[str, ResearchArtifact] = {}
        for location in arrangement.locations:
            artifact = composition.get_by_id(location.artifact_id)
            if artifact is not None:
                expected[location.path] = artifact

        # Each file is hashed only with the algorithms its artifact can be
        # checked with; files outside the arrangement are not hashed at all.
        # Unkeyed algorithms come first so that a mismatch is reported with a
        # hash anyone can check (see _mismatch).
        hashers: dict[str, Hasher] = {}
        unverifiable: dict[str, str] = {}
        for path, artifact in expected.items():
            usable = cls._usable_algorithms(artifact, hmac_key, key_id)
            if usable:
                hashers[path] = Hasher(
                    tuple(sorted(usable, key=is_keyed)),
                    hmac_key=hmac_key,
                    key_id=key_id,
                )
            else:
                unverifiable[path] = cls._unverifiable_reason(
                    artifact, hmac_key, key_id
                )
        result = VerificationResult()

        for rel_filename, open_file in cls._iterate_package_files(package, subpath):
            artifact = expected.pop(rel_filename, None)
            if artifact is None:
                result.files_missing_in_arrangement.append(rel_filename)
                continue
            if rel_filename in unverifiable:
                result.files_unverifiable.append(
                    (rel_filename, unverifiable[rel_filename])
                )
                if cls.needs_key(artifact):
                    result.files_needing_key.append(rel_filename)
                continue
            with open_file() as f:
                file_hashes = hashers[rel_filename].hash_fileobj(f)
            if cls._only_keyed_disagree(artifact, file_hashes):
                result.files_wrong_key.append(rel_filename)
            else:
                mismatch = cls._mismatch(artifact, file_hashes)
                if mismatch is not None:
                    result.mismatched_hashes.append((rel_filename, *mismatch))

        # Files present in the arrangement but absent from the package
        result.files_missing_in_package = sorted(expected.keys())
        result.files_missing_in_arrangement.sort()
        result.mismatched_hashes.sort()
        result.files_unverifiable.sort()
        result.files_wrong_key.sort()
        result.files_needing_key.sort()
        return result

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def needs_key(artifact: ResearchArtifact) -> bool:
        """Whether only the HMAC key can make *artifact* checkable.

        True when it has a keyed hash and no unkeyed one tro-utils can
        compute, e.g. ``{hmac-sha256}`` or ``{hmac-sha256, blake3}``.
        """
        return any(is_keyed(h.algorithm) for h in artifact.hashes) and not any(
            not is_keyed(h.algorithm) and h.algorithm in SUPPORTED_ALGORITHMS
            for h in artifact.hashes
        )

    @staticmethod
    def _usable_algorithms(
        artifact: ResearchArtifact, hmac_key: bytes | None, key_id: str | None
    ) -> list[str]:
        """The algorithms of *artifact*'s hashes that can be recomputed."""
        return [
            h.algorithm
            for h in artifact.hashes
            if h.algorithm in SUPPORTED_ALGORITHMS
            and (
                not is_keyed(h.algorithm)
                or (hmac_key is not None and h.key_id == key_id)
            )
        ]

    @staticmethod
    def _unverifiable_reason(
        artifact: ResearchArtifact, hmac_key: bytes | None, key_id: str | None
    ) -> str:
        """Explain why none of *artifact*'s hashes can be recomputed."""
        if all(h.algorithm == "none" for h in artifact.hashes):
            return "recorded without a content hash (a symlink or other non-file)"
        names = ", ".join(sorted(h.label for h in artifact.hashes))
        if not any(is_keyed(h.algorithm) for h in artifact.hashes):
            return f"hashed only with {names}, which tro-utils cannot compute"
        if hmac_key is None:
            return f"hashed only with {names}; needs the HMAC key"
        given = f"key id {key_id!r}" if key_id else "no key id"
        return f"hashed only with {names}, but the key given has {given}"

    @staticmethod
    def _only_keyed_disagree(
        artifact: ResearchArtifact, file_hashes: list[HashValue]
    ) -> bool:
        """Whether the unkeyed hashes agree and only keyed ones differ.

        The unkeyed hashes vouch for the content, so the keyed ones were
        recomputed with a different key than the one recorded.
        """
        disagreeing = artifact.disagreeing(file_hashes)
        if not disagreeing or any(not is_keyed(h.algorithm) for h, _ in disagreeing):
            return False
        return any(
            not is_keyed(algorithm)
            for algorithm, _ in artifact.shared_slots(file_hashes)
        )

    @staticmethod
    def _mismatch(
        artifact: ResearchArtifact, file_hashes: list[HashValue]
    ) -> tuple[str, str] | None:
        """Return ``(expected, actual)`` hash strings if *file_hashes* disagree.

        See :meth:`ResearchArtifact.matches`.  The pair shown is the first
        hash that differs, or the main hash and the file's first hash when
        they share none.
        """
        try:
            if artifact.matches(file_hashes):
                return None
        except HashConflictError:
            pass
        disagreeing = artifact.disagreeing(file_hashes)
        if disagreeing:
            expected, actual = disagreeing[0]
        else:
            expected, actual = artifact.hash, file_hashes[0]
        return expected.to_string(), actual.to_string()

    @staticmethod
    def _iterate_package_files(
        package: str | pathlib.Path,
        subpath: str | None,
    ) -> Iterator[tuple[str, _Opener]]:
        """Yield ``(relative_path, open_file)`` pairs from *package*.

        Args:
            package: Directory or zip archive path.
            subpath: Optional path prefix to strip (directories inside zip).

        Yields:
            Tuples of ``(relative_filename, open_file)``, where
            ``open_file()`` opens the file for binary reading.  It is valid
            only until the next item is requested.
        """
        package = pathlib.Path(package)
        if package.is_dir():
            yield from ReplicationPackage._iter_directory(package, subpath)
        else:
            yield from ReplicationPackage._iter_zip(package, subpath)

    @staticmethod
    def _iter_directory(
        root: pathlib.Path,
        subpath: str | None,
    ) -> Iterator[tuple[str, _Opener]]:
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
            yield rel, lambda filepath=filepath: open(filepath, "rb")

    @staticmethod
    def _iter_zip(
        zip_path: pathlib.Path,
        subpath: str | None,
    ) -> Iterator[tuple[str, _Opener]]:
        with zipfile.ZipFile(zip_path, "r") as zf:
            for fileinfo in zf.infolist():
                # ``zip -r`` stores an entry for each directory; only files
                # are part of an arrangement.
                if fileinfo.is_dir():
                    continue
                rel = ReplicationPackage._apply_subpath(fileinfo.filename, subpath)
                if rel is None:
                    continue
                yield rel, lambda fileinfo=fileinfo: zf.open(fileinfo)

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
