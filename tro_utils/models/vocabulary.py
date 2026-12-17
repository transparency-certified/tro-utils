"""The TROV version declarations are written in, and checks against it."""

from __future__ import annotations

from typing import Any

from packaging.version import Version

TROV_VOCABULARY_VERSION = Version("0.2")


def trov_namespace(version: str) -> str:
    """Return the namespace TROV *version* defines its terms under."""
    return f"https://w3id.org/trace/trov/{version}#"


#: The namespace of :data:`TROV_VOCABULARY_VERSION`.
TROV_NAMESPACE = trov_namespace(str(TROV_VOCABULARY_VERSION))

# What every TROV namespace starts with, whatever its version.
_TROV_NAMESPACE_ROOT = "https://w3id.org/trace/trov/"


def validate_trov_types(value: Any, defined: Any, role: str) -> None:
    """Raise if *value* names a TROV term TROV does not define as a *role*.

    A TROV term is recognised written as a compact ``trov:`` name or as a
    full IRI, under any version's namespace; under any but
    :data:`TROV_NAMESPACE`, it is not a term of the version written.  Terms
    under another prefix are the TRS's own and are not checked.

    Args:
        value: An ``@type``: one type, or a list of them.
        defined: The :class:`~tro_utils.TROVTypeEnum` listing the types TROV
            defines for *role*.
        role: What the typed node is, for the error message, e.g.
            ``"capability"``.

    Raises:
        ValueError: If a TROV term in *value* is not one of *defined*.
    """
    for type_ in value if isinstance(value, list) else [value]:
        if not isinstance(type_, str):
            continue
        if type_.startswith(TROV_NAMESPACE):
            compact = "trov:" + type_[len(TROV_NAMESPACE) :]
        elif type_.startswith(("trov:", _TROV_NAMESPACE_ROOT)):
            compact = type_
        else:
            continue
        if compact not in defined:
            raise ValueError(
                f"{type_!r} is not a {role} type TROV "
                f"{TROV_VOCABULARY_VERSION} defines; it defines "
                f"{', '.join(defined.values)}"
            )
