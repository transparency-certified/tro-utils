"""Abstract base class for all TRO data model objects."""

from __future__ import annotations

import datetime
import re
from abc import ABC, abstractmethod
from typing import Any


def ensure_aware(value: datetime.datetime | None) -> datetime.datetime | None:
    """Return *value* as a timezone-aware datetime.

    Every timestamp recorded in a TRO must be unambiguous, so naive datetimes
    are assumed to denote local wall-clock time and get the system's current
    UTC offset attached.  Values that already carry a ``tzinfo`` (and ``None``)
    pass through untouched.

    Args:
        value: A datetime to normalise, or ``None``.

    Returns:
        A timezone-aware datetime for the same instant, or ``None``.
    """
    if value is None or value.tzinfo is not None:
        return value
    return value.astimezone()


def read_timestamp(value: str) -> datetime.datetime:
    """Parse a timestamp read from a declaration, assuming UTC if it has no offset.

    Unlike :func:`ensure_aware`, which is for values the user gives now, a
    naive timestamp in a declaration was written on a host whose zone is
    unknown, so the reader's zone is no better a guess than any other.  UTC
    at least reads the same everywhere.

    Args:
        value: An ISO 8601 date-time.

    Returns:
        A timezone-aware datetime.

    Raises:
        ValueError: If *value* is not an ISO 8601 date-time.
    """
    parsed = datetime.datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=datetime.timezone.utc)
    return parsed


def aware_now() -> datetime.datetime:
    """Return the current local time as a timezone-aware datetime."""
    return datetime.datetime.now().astimezone()


def natural_id_key(value: str) -> tuple:
    """Sort key ordering embedded integers numerically rather than as text.

    A plain string sort puts ``artifact/10`` before ``artifact/2``; this key
    keeps the digit runs in numeric order.  Each part is tagged with a type
    rank so numeric and non-numeric parts never compare against each other.

    Args:
        value: An ``@id`` or similar string containing digit runs.

    Returns:
        A tuple suitable for use as a ``sorted()`` key.
    """
    return tuple(
        (0, int(part), "") if part.isdigit() else (1, 0, part)
        for part in re.split(r"(\d+)", value)
    )


class TROVModel(ABC):
    """Abstract base for all TROV model objects.

    Every concrete subclass must implement ``to_jsonld()`` and ``from_jsonld()``
    to support full JSON-LD round-trip serialisation.
    """

    @abstractmethod
    def to_jsonld(self) -> dict[str, Any]:
        """Serialise this object to a JSON-LD compatible dict."""

    @classmethod
    @abstractmethod
    def from_jsonld(cls, data: dict[str, Any]) -> "TROVModel":
        """Deserialise an instance from a JSON-LD compatible dict."""
