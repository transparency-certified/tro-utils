"""Tests for the TROV 0.2 capability and attribute enums."""

import pytest

from tro_utils import TROAttributeType, TROVCapability, TRPAttribute


class TestTROVEnums:
    def test_trov_0_2_terms(self):
        """Each enum lists exactly the terms TROV 0.2 defines for it."""
        assert set(TROVCapability.values) == {
            "trov:CanProvideInternetIsolation",
            "trov:CanRecordInternetAccess",
            "trov:CanIsolateEnvironment",
            "trov:CanPreventAuthorIntervention",
            "trov:CanExcludeInputs",
            "trov:CanExcludeOutputs",
            "trov:CanEnsureInputDataIncludedInTROPackage",
            "trov:CanRequireInputDataLocalBeforeRun",
            "trov:CanEnsureInputDataPersistsAfterRun",
            "trov:CanEnsureOutputDataIncludedInTROPackage",
            "trov:CanEnsureCodeIncludedInTROPackage",
            "trov:CanRecordSoftwareEnvironment",
            "trov:CanEnforceCapabilitiesTechnically",
        }
        assert set(TRPAttribute.values) == {
            "trov:InternetIsolation",
            "trov:InternetAccessRecording",
            "trov:EnvironmentIsolation",
            "trov:NonInteractiveExecution",
            "trov:RequiredInputDataLocalBeforeRun",
            "trov:SoftwareEnvironmentRecorded",
            "trov:CapabilitiesTechnicallyEnforced",
        }
        assert set(TROAttributeType.values) == {
            "trov:IdentifiesAllInputData",
            "trov:InputDataPersistedAfterRun",
            "trov:AllInputDataIncludedInTROPackage",
            "trov:OutputDataIncludedInTROPackage",
            "trov:CodeIncludedInTROPackage",
            "trov:InputsExcluded",
            "trov:OutputsExcluded",
        }

    @pytest.mark.parametrize(
        "attribute, capability",
        [
            (TRPAttribute.NET_ISOLATION, "trov:CanProvideInternetIsolation"),
            (TRPAttribute.RECORD_NETWORK, "trov:CanRecordInternetAccess"),
            (TRPAttribute.ENV_ISOLATION, "trov:CanIsolateEnvironment"),
            (TRPAttribute.NON_INTERACTIVE, "trov:CanPreventAuthorIntervention"),
            (
                TRPAttribute.REQUIRE_LOCAL_DATA,
                "trov:CanRequireInputDataLocalBeforeRun",
            ),
            (TRPAttribute.SOFTWARE_RECORD, "trov:CanRecordSoftwareEnvironment"),
            (
                TRPAttribute.MACHINE_ENFORCEMENT,
                "trov:CanEnforceCapabilitiesTechnically",
            ),
            (TROAttributeType.EXCLUDE_INPUT, "trov:CanExcludeInputs"),
            (TROAttributeType.EXCLUDE_OUTPUT, "trov:CanExcludeOutputs"),
            (
                TROAttributeType.ALL_DATA_INCLUDED,
                "trov:CanEnsureInputDataIncludedInTROPackage",
            ),
            (
                TROAttributeType.DATA_PERSIST,
                "trov:CanEnsureInputDataPersistsAfterRun",
            ),
            (
                TROAttributeType.OUTPUT_INCLUDED,
                "trov:CanEnsureOutputDataIncludedInTROPackage",
            ),
            (
                TROAttributeType.CODE_INCLUDED,
                "trov:CanEnsureCodeIncludedInTROPackage",
            ),
        ],
    )
    def test_translate_to_warranting_capability(self, attribute, capability):
        """translate finds the capability TROV says warrants the attribute."""
        assert TROVCapability.translate(attribute).value == capability

    def test_identifies_all_input_data_has_no_capability(self):
        """TROV warrants it by performance attributes, not by a capability."""
        with pytest.raises(ValueError):
            TROVCapability.translate(TROAttributeType.IDENTIFIES_ALL_INPUT)

    def test_tro_attribute_is_not_a_performance_attribute(self):
        with pytest.raises(ValueError):
            TRPAttribute("trov:InputsExcluded")
