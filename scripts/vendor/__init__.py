# File: scripts/vendor/__init__.py
from .amd import AmdHandler
from .apple import AppleHandler
from .base import InstallResult, RawPCIDevice, VendorHandler, VerificationResult
from .intel import IntelHandler
from .nvidia import NvidiaHandler

VENDOR_HANDLERS = [NvidiaHandler(), AmdHandler(), IntelHandler(), AppleHandler()]


def handler_for_pci_id(pci_vendor):
    for h in VENDOR_HANDLERS:
        if pci_vendor in h.pci_vendor_ids:
            return h
    return None


__all__ = [
    "VendorHandler",
    "RawPCIDevice",
    "InstallResult",
    "VerificationResult",
    "NvidiaHandler",
    "AmdHandler",
    "IntelHandler",
    "AppleHandler",
    "VENDOR_HANDLERS",
    "handler_for_pci_id",
]
