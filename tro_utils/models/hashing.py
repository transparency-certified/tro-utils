"""Hasher — computes the hashes recorded for an artifact.

A TRO may hash artifacts with several algorithms at once, among them the
keyed ``hmac-sha256``, whose secret key is never written to the declaration
(``trov:hashKeyId`` only names it).  A :class:`Hasher` reads a file once and
produces one :class:`~tro_utils.models.hash_value.HashValue` per algorithm.
"""

from __future__ import annotations

import hashlib
import hmac
import pathlib
from dataclasses import dataclass, field
from typing import BinaryIO

from .hash_value import HashValue

#: Algorithms used when none are asked for.
DEFAULT_ALGORITHMS = ("sha256",)

# TROV algorithm name -> hashlib constructor name.
_UNKEYED = {
    "sha256": "sha256",
    "sha384": "sha384",
    "sha512": "sha512",
    "sha3-256": "sha3_256",
    "sha3-384": "sha3_384",
    "sha3-512": "sha3_512",
    "blake2b": "blake2b",
    "blake2s": "blake2s",
}
# Keyed TROV algorithm name -> digest the HMAC is built on.
_KEYED = {"hmac-sha256": "sha256"}

#: Algorithms this module can compute.  TROV also permits ``blake3``, which
#: the standard library does not provide.
SUPPORTED_ALGORITHMS = tuple(_UNKEYED) + tuple(_KEYED)


def is_keyed(algorithm: str) -> bool:
    """Return whether *algorithm* needs a secret key."""
    return algorithm in _KEYED


@dataclass(frozen=True)
class Hasher:
    """Computes the hashes of a file for a fixed set of algorithms.

    Args:
        algorithms: TROV algorithm names, e.g. ``("hmac-sha256", "sha256")``.
        hmac_key: Secret key for the keyed algorithms.  Only required when
            one of *algorithms* is keyed.
        key_id: Name recorded as ``trov:hashKeyId`` on keyed hashes.
    """

    algorithms: tuple[str, ...] = DEFAULT_ALGORITHMS
    hmac_key: bytes | None = field(default=None, repr=False)
    key_id: str | None = None

    def __post_init__(self) -> None:
        # Drop duplicates but keep the order given.
        algorithms = tuple(dict.fromkeys(self.algorithms))
        if not algorithms:
            raise ValueError("At least one hash algorithm is required")
        unsupported = [a for a in algorithms if a not in SUPPORTED_ALGORITHMS]
        if unsupported:
            raise ValueError(
                f"Unsupported hash algorithm(s): {unsupported}. "
                f"Supported: {list(SUPPORTED_ALGORITHMS)}"
            )
        keyed = [a for a in algorithms if is_keyed(a)]
        if keyed and self.hmac_key is None:
            raise ValueError(f"An HMAC key is required to hash with {keyed}")
        if keyed and not self.hmac_key:
            # Anyone could recompute hashes keyed with nothing.
            raise ValueError("The HMAC key must not be empty")
        object.__setattr__(self, "algorithms", algorithms)

    def slot(self, algorithm: str) -> tuple[str, str | None]:
        """Return the ``(algorithm, key_id)`` this hasher records for *algorithm*."""
        return (algorithm, self.key_id if is_keyed(algorithm) else None)

    def hash_fileobj(self, f: BinaryIO) -> list[HashValue]:
        """Hash the remaining contents of the binary file object *f*."""
        digests = []
        for algorithm in self.algorithms:
            if is_keyed(algorithm):
                digests.append(hmac.new(self.hmac_key, digestmod=_KEYED[algorithm]))
            else:
                digests.append(hashlib.new(_UNKEYED[algorithm]))
        for chunk in iter(lambda: f.read(65536), b""):
            for digest in digests:
                digest.update(chunk)
        return [
            HashValue(algorithm, digest.hexdigest(), self.slot(algorithm)[1])
            for algorithm, digest in zip(self.algorithms, digests)
        ]

    def hash_file(self, path: str | pathlib.Path) -> list[HashValue]:
        """Hash the file at *path*."""
        with open(path, "rb") as f:
            return self.hash_fileobj(f)
