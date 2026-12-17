"""Top-level package for Transparent Research Object utils."""

from enum import Enum, EnumMeta

__author__ = """Kacper Kowalik"""
__email__ = "xarthisius.kk@gmail.com"

try:
    from importlib.metadata import version, PackageNotFoundError

    __version__ = version("tro-utils")
except PackageNotFoundError:
    __version__ = "unknown"


class MetaEnum(EnumMeta):
    @property
    def values(cls):
        return [member.value for member in cls]

    def __contains__(cls, item):
        return item in cls.values

    def translate(cls, source_member):
        try:
            return cls[source_member.name]
        except (KeyError, AttributeError):
            raise ValueError(
                f"No corresponding member in {cls.__name__} for {source_member}"
            )


class TROVTypeEnum(Enum, metaclass=MetaEnum):
    pass


class TROVCapability(TROVTypeEnum):
    """The TRS capability types TROV 0.2 defines."""

    RECORD_NETWORK = "trov:CanRecordInternetAccess"
    NET_ISOLATION = "trov:CanProvideInternetIsolation"
    ENV_ISOLATION = "trov:CanIsolateEnvironment"
    NON_INTERACTIVE = "trov:CanPreventAuthorIntervention"
    EXCLUDE_INPUT = "trov:CanExcludeInputs"
    EXCLUDE_OUTPUT = "trov:CanExcludeOutputs"
    ALL_DATA_INCLUDED = "trov:CanEnsureInputDataIncludedInTROPackage"
    REQUIRE_LOCAL_DATA = "trov:CanRequireInputDataLocalBeforeRun"
    DATA_PERSIST = "trov:CanEnsureInputDataPersistsAfterRun"
    OUTPUT_INCLUDED = "trov:CanEnsureOutputDataIncludedInTROPackage"
    CODE_INCLUDED = "trov:CanEnsureCodeIncludedInTROPackage"
    SOFTWARE_RECORD = "trov:CanRecordSoftwareEnvironment"
    MACHINE_ENFORCEMENT = "trov:CanEnforceCapabilitiesTechnically"


class TRPAttribute(TROVTypeEnum):
    """The performance (TRP) attribute types TROV 0.2 defines.

    Each shares its member name with the :class:`TROVCapability` that
    warrants it, so ``TROVCapability.translate`` finds that capability.
    """

    RECORD_NETWORK = "trov:InternetAccessRecording"
    NET_ISOLATION = "trov:InternetIsolation"
    ENV_ISOLATION = "trov:EnvironmentIsolation"
    NON_INTERACTIVE = "trov:NonInteractiveExecution"
    REQUIRE_LOCAL_DATA = "trov:RequiredInputDataLocalBeforeRun"
    SOFTWARE_RECORD = "trov:SoftwareEnvironmentRecorded"
    MACHINE_ENFORCEMENT = "trov:CapabilitiesTechnicallyEnforced"


class TROAttributeType(TROVTypeEnum):
    """The TRO attribute types TROV 0.2 defines.

    A member warranted directly by a capability shares its name with that
    :class:`TROVCapability`.  ``IDENTIFIES_ALL_INPUT`` has none: it is
    warranted by attributes of the TRO's performances.
    """

    IDENTIFIES_ALL_INPUT = "trov:IdentifiesAllInputData"
    DATA_PERSIST = "trov:InputDataPersistedAfterRun"
    ALL_DATA_INCLUDED = "trov:AllInputDataIncludedInTROPackage"
    OUTPUT_INCLUDED = "trov:OutputDataIncludedInTROPackage"
    CODE_INCLUDED = "trov:CodeIncludedInTROPackage"
    EXCLUDE_INPUT = "trov:InputsExcluded"
    EXCLUDE_OUTPUT = "trov:OutputsExcluded"
