from typing import TYPE_CHECKING

from backend.commercial.branding import BrandingManager
from backend.commercial.security import LicenseManager, PrivacyPinManager

if TYPE_CHECKING:
    from backend.commercial.analytics import CommercialAnalytics

__all__ = [
    "BrandingManager",
    "LicenseManager",
    "PrivacyPinManager",
    "CommercialAnalytics",
]


def __getattr__(name: str):
    if name == "CommercialAnalytics":
        from backend.commercial.analytics import CommercialAnalytics
        return CommercialAnalytics
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
