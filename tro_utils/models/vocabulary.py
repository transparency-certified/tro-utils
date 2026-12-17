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


def compact_trov(value: Any) -> Any:
    """Return *value* with each IRI in :data:`TROV_NAMESPACE` written as its
    ``trov:`` compact IRI.

    Both forms name the same resource, so any comparison of TROV terms or of
    identifiers -- types, capability ``@id`` values, warrants -- compares them
    compacted; the ``trov:`` form is also the one the enums list.

    Args:
        value: An IRI, or a list of them.

    Returns:
        *value* in the same shape, its TROV 0.2 IRIs compacted.
    """

    def compact(type_: Any) -> Any:
        if isinstance(type_, str) and type_.startswith(TROV_NAMESPACE):
            return "trov:" + type_[len(TROV_NAMESPACE) :]
        return type_

    if isinstance(value, list):
        return [compact(type_) for type_ in value]
    return compact(value)


def format_types(value: Any) -> str:
    """Return an ``@type`` for display: TROV 0.2 terms as their ``trov:``
    names, several types separated by commas."""
    types = compact_trov(value)
    return ", ".join(types) if isinstance(types, list) else str(types)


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
        compact = compact_trov(type_)
        if not compact.startswith(("trov:", _TROV_NAMESPACE_ROOT)):
            continue
        if compact not in defined:
            raise ValueError(
                f"{type_!r} is not a {role} type TROV "
                f"{TROV_VOCABULARY_VERSION} defines; it defines "
                f"{', '.join(defined.values)}"
            )
