"""Deficit-matching clearing house with waste-aware offer sizing.

Self-contained (stdlib only) matching engine: feed it announced deficits and
announced surpluses, get back transfers sized to the actual gap.
"""
from clearing_house.engine import (
    ClearingHouse,
    ClearingReport,
    Need,
    Surplus,
    Transfer,
    size_offer,
)

__all__ = [
    "ClearingHouse",
    "ClearingReport",
    "Need",
    "Surplus",
    "Transfer",
    "size_offer",
]
