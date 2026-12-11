"""RF Spin-Echo with one of the group's denoise methods applied before plotting.
Each class is its own entry in the scan list; the method code is in common/denoise.py."""

from sequences.rf_se import SequenceRF_SE


class SequenceRF_SE_Wiener(SequenceRF_SE, registry_key="rf_se_wiener"):
    denoise_method = "wiener"

    @classmethod
    def get_readable_name(self) -> str:
        return "RF Spin-Echo + Multichannel Wiener"

    @classmethod
    def get_description(self) -> str:
        return "RF Spin-Echo, EMI removed with regularized multichannel Wiener filtering"


class SequenceRF_SE_Gaussian(SequenceRF_SE, registry_key="rf_se_gaussian"):
    denoise_method = "gaussian"

    @classmethod
    def get_readable_name(self) -> str:
        return "RF Spin-Echo + Gaussian Smoothing"

    @classmethod
    def get_description(self) -> str:
        return "RF Spin-Echo, smoothed with a Gaussian filter (no EMI channels needed)"


class SequenceRF_SE_Direct(SequenceRF_SE, registry_key="rf_se_direct"):
    denoise_method = "direct"

    @classmethod
    def get_readable_name(self) -> str:
        return "RF Spin-Echo + Direct Noise Subtraction"

    @classmethod
    def get_description(self) -> str:
        return "RF Spin-Echo, EMI channels subtracted directly"


class SequenceRF_SE_Hybrid(SequenceRF_SE, registry_key="rf_se_hybrid"):
    denoise_method = "hybrid"

    @classmethod
    def get_readable_name(self) -> str:
        return "RF Spin-Echo + Wiener & Gaussian"

    @classmethod
    def get_description(self) -> str:
        return "RF Spin-Echo, Wiener EMI removal followed by Gaussian smoothing"


class SequenceRF_SE_WienerBest(SequenceRF_SE, registry_key="rf_se_wiener_best"):
    denoise_method = "wiener_best"

    @classmethod
    def get_readable_name(self) -> str:
        return "RF Spin-Echo + Best Wiener FIR"

    @classmethod
    def get_description(self) -> str:
        return "RF Spin-Echo, Wiener EMI removal with the grid-search best settings"
