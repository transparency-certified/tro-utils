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
    """Return *value*, an IRI, as a ``trov:`` compact IRI if it is in
    :data:`TROV_NAMESPACE`, and unchanged otherwise.

    Both forms name the same resource, so any comparison of TROV terms or of
    identifiers -- types, capability ``@id`` values, warrants -- compares them
    compacted; the ``trov:`` form is also the one the enums list.
    """
    if isinstance(value, str) and value.startswith(TROV_NAMESPACE):
        return "trov:" + value[len(TROV_NAMESPACE) :]
    return value


def as_list(value: Any) -> list[Any]:
    """Return a JSON-LD value that may be one item or an array as a list."""
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def trov_keys(node: dict[str, Any], term: str) -> list[str]:
    """Return the keys of *node* that name the TROV property *term*, a
    ``trov:`` name, whether written that way or as a full IRI."""
    return [key for key in node if compact_trov(key) == term]


def reference_id(value: Any) -> str | None:
    """Return the ``@id`` of *value* if it is one reference, a node such as
    ``{"@id": "https://..."}`` with nothing else in it, and ``None``
    otherwise."""
    if isinstance(value, dict) and set(value) == {"@id"}:
        if isinstance(value["@id"], str):
            return value["@id"]
    return None


def is_trov_term(value: Any) -> bool:
    """Return whether *value* names a TROV term, under any version's
    namespace, as a ``trov:`` compact IRI or in full."""
    return isinstance(value, str) and value.startswith(("trov:", _TROV_NAMESPACE_ROOT))


def single_type(
    node: dict[str, Any], role: str, error: type[Exception] = ValueError
) -> str:
    """Return the ``@type`` of *node*, which TROV gives one type, a string.

    TROV allows several types only on the TRO, the TRS and artifacts; a
    capability, a performance attribute and a TRO attribute each have one.

    Args:
        node: The JSON-LD node.
        role: What the node is, for the error message, e.g. ``"capability"``.
        error: The exception to raise -- a ``RuntimeError`` when reading a
            declaration, as for other declarations that cannot be read.

    Raises:
        error: If the node has no ``@type``, or anything but one string.
    """
    type_ = node.get("@type")
    if not isinstance(type_, str):
        raise error(
            f"A {role} has one @type, a string; {node.get('@id', 'one')!r} "
            f"has {type_!r}"
        )
    return type_


def validate_trov_types(value: str, defined: Any, role: str) -> None:
    """Raise if *value* names a TROV term TROV does not define as a *role*.

    A TROV term is recognised written as a compact ``trov:`` name or as a
    full IRI, under any version's namespace; under any but
    :data:`TROV_NAMESPACE`, it is not a term of the version written.  Terms
    under another prefix are the TRS's own and are not checked.

    Args:
        value: An ``@type``.
        defined: The :class:`~tro_utils.TROVTypeEnum` listing the types TROV
            defines for *role*.
        role: What the typed node is, for the error message, e.g.
            ``"capability"``.

    Raises:
        ValueError: If *value* is a TROV term not one of *defined*.
    """
    if is_trov_term(value) and compact_trov(value) not in defined:
        raise ValueError(
            f"{value!r} is not a {role} type TROV "
            f"{TROV_VOCABULARY_VERSION} defines; it defines "
            f"{', '.join(defined.values)}"
        )
