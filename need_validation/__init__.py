"""Need-announcement validation and anti-inflation checks.

Self-contained, standard-library only. Typical use::

    from need_validation import NeedAnnouncement, NeedValidator

    validator = NeedValidator()
    result = validator.validate(NeedAnnouncement(
        agent_id="inst-eu", resource="energy", quantity=2500, urgency=0.99,
        tick=42, stock=900, consumption_rate=200,
    ))
    result.verdict, result.quantity, result.urgency, result.flags
"""
from .models import Flag, NeedAnnouncement, ValidationResult, Verdict
from .validator import NeedValidator, ValidationReport, ValidatorConfig

__all__ = [
    "Flag",
    "NeedAnnouncement",
    "NeedValidator",
    "ValidationReport",
    "ValidationResult",
    "ValidatorConfig",
    "Verdict",
]
