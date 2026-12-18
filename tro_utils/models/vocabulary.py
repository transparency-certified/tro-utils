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

#: The prefixes every declaration binds, and what each stands for.
CORE_CONTEXT = {
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
    "trov": TROV_NAMESPACE,
    "schema": "https://schema.org/",
}

#: ``rdf:type`` in full: a key that is a second way to give a node a type.
RDF_TYPE = CORE_CONTEXT["rdf"] + "type"

# The namespaces of the vocabularies whose terms tro-utils reads or
# writes: schema.org under either scheme, and TROV under any version.
_RESERVED_NAMESPACES = (
    CORE_CONTEXT["rdf"],
    CORE_CONTEXT["rdfs"],
    "https://schema.org/",
    "http://schema.org/",
    _TROV_NAMESPACE_ROOT,
)


def expand_iri(value: Any, context: dict[str, Any] | None = None) -> Any:
    """Return what *value*, a key or a type, stands for under *context*.

    This is JSON-LD's IRI expansion, as far as tro-utils needs it: a term
    the context defines is replaced by its ``@id`` (or ``@reverse``), a
    compact IRI whose prefix it defines by the prefix's IRI and the rest,
    and a keyword or anything else is left as it is.  schema.org under
    ``http`` is given as under ``https``, as both name the same terms.

    Checks compare what keys mean, not how they are spelled, so that an
    alias or a new prefix is not a way around them.

    Args:
        value: A key or type.  Anything but a string is returned as is.
        context: The context, by default :data:`CORE_CONTEXT`.
    """
    context = CORE_CONTEXT if context is None else context
    seen: set[str] = set()
    while isinstance(value, str) and not value.startswith("@"):
        if value in context:
            term, rest = value, ""
        else:
            term, colon, rest = value.partition(":")
            if not colon or rest.startswith("//") or term not in context:
                break
        if term in seen:
            break
        seen.add(term)
        # A term definition: an IRI, or a node giving one.
        definition = context[term]
        if isinstance(definition, dict):
            definition = definition.get("@id", definition.get("@reverse"))
        if not isinstance(definition, str):
            break
        value = definition + rest
    if isinstance(value, str) and value.startswith("http://schema.org/"):
        value = "https://schema.org/" + value[len("http://schema.org/") :]
    return value


def is_reserved_iri(iri: Any) -> bool:
    """Return whether *iri*, expanded, is a keyword or a term of the rdf,
    rdfs, schema or trov vocabularies."""
    return isinstance(iri, str) and (
        iri.startswith("@") or iri.startswith(_RESERVED_NAMESPACES)
    )


def encloses_reserved(iri: str) -> bool:
    """Return whether a prefix standing for *iri* could spell a term of a
    reserved vocabulary: whether *iri* starts one of their namespaces."""
    return any(namespace.startswith(iri) for namespace in _RESERVED_NAMESPACES)


def type_names_problem(value: Any) -> str | None:
    """Return what keeps *value*, an ``@type`` a node of the TRS's own
    gives, from being one, or ``None``.

    It must be a name, or a non-empty list of names, none of them a keyword
    such as ``@json`` or a TROV class, which would make it a TROV node.
    """
    types = as_list(value)
    if not types or not all(isinstance(t, str) and t for t in types):
        return f"@type must be a name or a list of names; got {value!r}"
    for type_ in types:
        expanded = expand_iri(type_)
        if expanded.startswith("@") or expanded.startswith(_TROV_NAMESPACE_ROOT):
            return f"@type must not be a keyword or a TROV class; got {type_!r}"
    return None


def compact_trov(value: Any) -> Any:
    """Return *value*, an IRI, as a ``trov:`` compact IRI if it is in
    :data:`TROV_NAMESPACE`, and unchanged otherwise.

    Both forms name the same resource, so any comparison of TROV terms, such
    as types, compares them compacted; the ``trov:`` form is also the one the
    enums list.  Identifiers need not be: a capability, procedure or custom
    term ``@id`` is never a TROV term.
    """
    if isinstance(value, str) and value.startswith(TROV_NAMESPACE):
        return "trov:" + value[len(TROV_NAMESPACE) :]
    return value


def as_list(value: Any) -> list[Any]:
    """Return a JSON-LD value that may be one item or an array as a list."""
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def trov_name(value: Any) -> str | None:
    """Return the local name of *value* if it names a TROV term, under the
    ``trov`` prefix or in full under any version's namespace."""
    if not isinstance(value, str):
        return None
    if value.startswith("trov:"):
        return value[len("trov:") :]
    if value.startswith(_TROV_NAMESPACE_ROOT):
        _, hash_, name = value[len(_TROV_NAMESPACE_ROOT) :].partition("#")
        return name if hash_ else None
    return None


def trov_keys(node: dict[str, Any], term: str) -> list[str]:
    """Return the keys of *node* that name the TROV property *term*, a
    ``trov:`` name: written that way, as a full IRI, or as a full IRI under
    another TROV version's namespace -- the last so that it is reported
    rather than passed over.  See :func:`trov_key_problem`.

    A key whose value is ``null`` is left out: JSON-LD ignores it, so it
    gives *term* no value, and a reader drops it (see
    :func:`null_trov_keys`).
    """
    name = term[len("trov:") :]
    return [key for key in node if trov_name(key) == name and node[key] is not None]


def null_trov_keys(node: dict[str, Any], term: str) -> list[str]:
    """Return the keys of *node* naming *term*, under any spelling, whose
    value is ``null``; a reader drops them, as JSON-LD ignores them."""
    name = term[len("trov:") :]
    return [key for key in node if trov_name(key) == name and node[key] is None]


def read_trov_key(node: dict[str, Any], term: str) -> tuple[str | None, Any]:
    """Return the one key of *node* naming *term* and its value.

    ``(None, None)`` when there is none, when there are several, or when the
    one there is names *term* under another TROV version's namespace.  Such
    keys are left for :func:`trov_key_problem` to report.
    """
    keys = trov_keys(node, term)
    if len(keys) == 1 and compact_trov(keys[0]) == term:
        return keys[0], node[keys[0]]
    return None, None


def trov_key_problem(rest: dict[str, Any], term: str, read: bool) -> str | None:
    """Return what is wrong with the keys naming *term* that are left in
    *rest* after :func:`read_trov_key`, or ``None``.

    Args:
        rest: The keys of a node not read into typed fields.
        term: A ``trov:`` name.
        read: Whether a value for *term* was read from the node.

    Returns:
        A message when a key names *term* under another TROV version's
        namespace, or when *term* is given more than once.  One key left
        over for another reason -- a malformed value the reader skipped --
        is the caller's to report.
    """
    keys = trov_keys(rest, term)
    for key in keys:
        if compact_trov(key) != term:
            return (
                f"{key!r} is not a term of TROV {TROV_VOCABULARY_VERSION}; "
                f"write {term}"
            )
    if len(keys) > 1 or (keys and read):
        return f"{term} is given more than once: {keys}"
    return None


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
