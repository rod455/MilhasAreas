"""MilhasAreas — busca de passagens com milhas usando a Partner API do seats.aero."""

from .api import (
    AuthError,
    NetworkBlocked,
    RateLimited,
    SeatsAeroClient,
    SeatsAeroError,
)
from .format import Offer, to_offers

__version__ = "0.1.0"

__all__ = [
    "AuthError",
    "NetworkBlocked",
    "Offer",
    "RateLimited",
    "SeatsAeroClient",
    "SeatsAeroError",
    "to_offers",
]
