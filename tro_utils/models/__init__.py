"""OOP data models for Transparent Research Objects (TRO)."""

from .hash_value import HashValue
from .agent import Agent, ORGANIZATION, PERSON
from .artifact import ResearchArtifact
from .composition import ArtifactComposition, CompositionFingerprint
from .arrangement import ArtifactArrangement, ArtifactLocation
from .trs import (
    CustomTerm,
    OperatingProcedure,
    TrustedResearchSystem,
    TRSCapability,
)
from .tsa import TimeStampingAuthority
from .attribute import TROAttribute
from .performance import (
    TrustedResearchPerformance,
    PerformanceAttribute,
    ArrangementBinding,
)
from .tro import TransparentResearchObject

__all__ = [
    "HashValue",
    "Agent",
    "ORGANIZATION",
    "PERSON",
    "ResearchArtifact",
    "ArtifactComposition",
    "CompositionFingerprint",
    "ArtifactArrangement",
    "ArtifactLocation",
    "TrustedResearchSystem",
    "TRSCapability",
    "OperatingProcedure",
    "CustomTerm",
    "TimeStampingAuthority",
    "TROAttribute",
    "TrustedResearchPerformance",
    "PerformanceAttribute",
    "ArrangementBinding",
    "TransparentResearchObject",
]
